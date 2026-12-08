"""Automation tables (WP-029; ADR-035). Tenant-scoped with RLS (migration 0025).

Definitions (business rules, routing rules, triggers) and settings (routing per record type,
auto-assignment per group) are edited by admins. Technician availability, the round robin turns
and the run log are written by the engine. Nothing here stores record values: rules hold codes
and IDs only, the run log names fields, not what was in them.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.automation.domain.assignment import AssignMethod, Availability
from app.modules.automation.domain.rules import RuleState
from app.shared.db.models import (
    Actors,
    Base,
    TenantEntity,
    TenantKeyed,
    TenantScoped,
    Timestamps,
    UuidPrimaryKey,
    Versioned,
)


def _codes(column: str, values: Any) -> str:  # noqa: ANN401 - any StrEnum class
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _group_fk(column: str, name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", column], ["support_groups.tenant_id", "support_groups.id"], name=name
    )


class BusinessRule(TenantEntity):
    """A business rule: runs inside the save of one record type (REQ-RUL-001..005)."""

    __tablename__ = "business_rules"
    __table_args__ = (
        CheckConstraint(_codes("state", RuleState), name="state_code"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 200", name="name_length"),
        CheckConstraint("cardinality(events) BETWEEN 1 AND 2", name="events_present"),
        Index("ix_business_rules_tenant_type_position", "tenant_id", "record_type", "position"),
    )

    record_type: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    events: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    site_id: Mapped[uuid.UUID | None]
    conditions: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    stop_after: Mapped[bool] = mapped_column(Boolean, server_default="false")
    position: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20), server_default=RuleState.DRAFT.value)
    owner_id: Mapped[uuid.UUID | None]


class RoutingRule(TenantEntity):
    """An ordered routing rule: conditions → a group (REQ-ASG-001)."""

    __tablename__ = "routing_rules"
    __table_args__ = (
        CheckConstraint(_codes("state", RuleState), name="state_code"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 200", name="name_length"),
        _group_fk("group_id", "fk_routing_rules_group"),
        Index("ix_routing_rules_tenant_type_position", "tenant_id", "record_type", "position"),
        Index("ix_routing_rules_tenant_group", "tenant_id", "group_id"),
    )

    record_type: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    conditions: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    site_id: Mapped[uuid.UUID | None]
    group_id: Mapped[uuid.UUID]
    overwrite: Mapped[bool] = mapped_column(Boolean, server_default="false")
    position: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20), server_default=RuleState.DRAFT.value)


class RoutingSettings(TenantKeyed, Timestamps, Actors, Versioned, Base):
    """Per record type: the fallback group and whether a category suggests one (REQ-ASG-001)."""

    __tablename__ = "routing_settings"
    __table_args__ = (_group_fk("fallback_group_id", "fk_routing_settings_fallback"),)

    record_type: Mapped[str] = mapped_column(String(30), primary_key=True)
    fallback_group_id: Mapped[uuid.UUID | None]
    use_category_group: Mapped[bool] = mapped_column(Boolean, server_default="true")


class TransitionSetting(TenantKeyed, Timestamps, Actors, Versioned, Base):
    """One life-cycle action's settings: who, when, confirmation, "after" (REQ-WF-003, 004).

    No row: the action behaves as before (permission only).
    """

    __tablename__ = "transition_settings"
    __table_args__ = (
        CheckConstraint("jsonb_typeof(after_actions) = 'array'", name="after_actions_array"),
    )

    record_type: Mapped[str] = mapped_column(String(30), primary_key=True)
    action: Mapped[str] = mapped_column(String(40), primary_key=True)
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(80)), server_default="{}")
    group_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    relatives: Mapped[list[str]] = mapped_column(ARRAY(String(30)), server_default="{}")
    conditions: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confirmation: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    after_actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")


class AssignmentSettings(TenantKeyed, Timestamps, Actors, Versioned, Base):
    """Auto-assignment of one support group (REQ-ASG-002); off unless switched on (D-097)."""

    __tablename__ = "assignment_settings"
    __table_args__ = (
        CheckConstraint(_codes("method", AssignMethod), name="method_code"),
        CheckConstraint("load_cap IS NULL OR load_cap BETWEEN 1 AND 1000", name="load_cap_range"),
        _group_fk("group_id", "fk_assignment_settings_group"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    method: Mapped[str] = mapped_column(String(20), server_default=AssignMethod.ROUND_ROBIN.value)
    # Record types it applies to (every type when empty).
    record_types: Mapped[list[str]] = mapped_column(ARRAY(String(30)), server_default="{}")
    on_create: Mapped[bool] = mapped_column(Boolean, server_default="true")
    on_move: Mapped[bool] = mapped_column(Boolean, server_default="true")
    unassigned_only: Mapped[bool] = mapped_column(Boolean, server_default="true")
    count_paused: Mapped[bool] = mapped_column(Boolean, server_default="false")
    load_cap: Mapped[int | None]


class AssignmentTurn(TenantKeyed, Base):
    """When a member last got a record by auto-assignment in a group (round robin, ties)."""

    __tablename__ = "assignment_turns"
    __table_args__ = (_group_fk("group_id", "fk_assignment_turns_group"),)

    group_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    last_assigned_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TechnicianAvailability(TenantKeyed, Base):
    """A technician's own Available / Away state (REQ-ASG-006; D-097). No row: available."""

    __tablename__ = "technician_availability"
    __table_args__ = (CheckConstraint(_codes("state", Availability), name="state_code"),)

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(20))
    changed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    changed_by: Mapped[uuid.UUID | None]


class AutomationTrigger(TenantEntity):
    """A trigger: runs after a change is committed, from its event (REQ-RUL-009, 010)."""

    __tablename__ = "automation_triggers"
    __table_args__ = (
        CheckConstraint(_codes("state", RuleState), name="state_code"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 200", name="name_length"),
        CheckConstraint("cardinality(events) >= 1", name="events_present"),
        Index(
            "ix_automation_triggers_tenant_type_position", "tenant_id", "record_type", "position"
        ),
    )

    record_type: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    events: Mapped[list[str]] = mapped_column(ARRAY(String(80)))
    site_id: Mapped[uuid.UUID | None]
    conditions: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # REQ-RUL-028 AC2: never fires on the change its own action made unless the admin allows it.
    fire_on_own_change: Mapped[bool] = mapped_column(Boolean, server_default="false")
    position: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20), server_default=RuleState.DRAFT.value)
    owner_id: Mapped[uuid.UUID | None]


class AutomationRun(UuidPrimaryKey, TenantScoped, Base):
    """One automation step on one record (the execution log, REQ-RUL-006, 028; kept 30 days).

    Insert-only. `detail` names fields, rules, methods and loads, never the record's values.
    """

    __tablename__ = "automation_runs"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('business_rule', 'routing', 'assignment', 'trigger', 'loop_guard',"
            " 'failure_alert')",
            name="kind_code",
        ),
        Index("ix_automation_runs_tenant_record", "tenant_id", "record_id", "occurred_at"),
        Index("ix_automation_runs_tenant_time", "tenant_id", "occurred_at"),
        # REQ-RUL-027 (0231): a trigger's recent failures, and the run log filtered to one rule.
        Index(
            "ix_automation_runs_tenant_automation_occurred",
            "tenant_id",
            "automation_id",
            "occurred_at",
        ),
    )

    record_type: Mapped[str] = mapped_column(String(30))
    record_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20))
    automation_id: Mapped[uuid.UUID | None]
    automation_name: Mapped[str | None] = mapped_column(String(200))
    outcome: Mapped[str] = mapped_column(String(30))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    change_id: Mapped[uuid.UUID | None]
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())


# --- visual workflows (WP-048b S1, ADR-043; migration 0105) -----------------------------------

_WORKFLOW_RECORD_TYPES = (
    "record_type IN ('incident', 'service_request', 'problem', 'change', 'release')"
)


class Workflow(TenantEntity):
    """A workflow: its draft definition, whether it runs, and its published version."""

    __tablename__ = "workflows"
    __table_args__ = (
        CheckConstraint(_WORKFLOW_RECORD_TYPES, name="record_type_code"),
        CheckConstraint("char_length(btrim(name)) BETWEEN 1 AND 200", name="name_length"),
        CheckConstraint("draft_problems >= 0", name="draft_problems"),
        CheckConstraint("jsonb_typeof(draft) = 'object'", name="draft_object"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"],
            ["users.tenant_id", "users.id"],
            name="fk_workflows_owner",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "service_identity_id"],
            ["users.tenant_id", "users.id"],
            name="fk_workflows_service_identity",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_workflows_tenant_id_id"),
        Index(
            "uq_workflows_tenant_type_name",
            "tenant_id",
            "record_type",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    record_type: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    draft: Mapped[dict[str, Any]] = mapped_column(JSONB)
    draft_problems: Mapped[int] = mapped_column(Integer, server_default="0")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    owner_id: Mapped[uuid.UUID | None]
    service_identity_id: Mapped[uuid.UUID | None]
    published_version: Mapped[int | None] = mapped_column(Integer)
    start_templates: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), server_default=text("'{}'::uuid[]")
    )


class WorkflowVersion(TenantKeyed, Base):
    """A published definition; never changed (REQ-WF-021)."""

    __tablename__ = "workflow_versions"
    __table_args__ = (
        CheckConstraint("number >= 1", name="number"),
        CheckConstraint("jsonb_typeof(definition) = 'object'", name="definition_object"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_versions_workflow",
            ondelete="RESTRICT",
        ),
    )

    workflow_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    published_at: Mapped[datetime] = mapped_column(server_default=func.now())
    published_by: Mapped[uuid.UUID | None]


class WorkflowInstance(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Versioned, Base):
    """One run of a workflow on one record; PostgreSQL holds its state (ADR-043 §3)."""

    __tablename__ = "workflow_instances"
    __table_args__ = (
        CheckConstraint(_WORKFLOW_RECORD_TYPES, name="record_type_code"),
        CheckConstraint(
            "status IN ('running', 'waiting', 'failed', 'finished', 'cancelled')",
            name="status_code",
        ),
        CheckConstraint(
            "started_how IN ('template', 'trigger', 'manual', 'sub_flow', 'catalog_item')",
            name="started_how_code",
        ),
        CheckConstraint("jsonb_typeof(state) = 'object'", name="state_object"),
        CheckConstraint(
            "failure IS NULL OR jsonb_typeof(failure) = 'object'", name="failure_object"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id", "version_number"],
            [
                "workflow_versions.tenant_id",
                "workflow_versions.workflow_id",
                "workflow_versions.number",
            ],
            name="fk_workflow_instances_version",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_workflow_instances_tenant_id_id"),
        Index(
            "uq_workflow_instances_live",
            "tenant_id",
            "workflow_id",
            "record_id",
            unique=True,
            postgresql_where=text("status IN ('running', 'waiting', 'failed')"),
        ),
        Index("ix_workflow_instances_tenant_record", "tenant_id", "record_type", "record_id"),
        Index("ix_workflow_instances_tenant_status", "tenant_id", "status", "workflow_id"),
        Index(
            "ix_workflow_instances_tenant_wake",
            "tenant_id",
            "wake_at",
            postgresql_where=text("wake_at IS NOT NULL"),
        ),
        # A sub-flow's child names its parent and the command waiting for it (0106, REQ-WF-017).
        ForeignKeyConstraint(
            ["tenant_id", "parent_instance_id"],
            ["workflow_instances.tenant_id", "workflow_instances.id"],
            name="fk_workflow_instances_parent",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(parent_instance_id IS NULL) = (parent_command IS NULL)", name="parent_pair"
        ),
        Index(
            "ix_workflow_instances_tenant_parent",
            "tenant_id",
            "parent_instance_id",
            postgresql_where=text("parent_instance_id IS NOT NULL"),
        ),
    )

    workflow_id: Mapped[uuid.UUID]
    parent_instance_id: Mapped[uuid.UUID | None]
    parent_command: Mapped[str | None] = mapped_column(String(20))
    version_number: Mapped[int] = mapped_column(Integer)
    record_type: Mapped[str] = mapped_column(String(20))
    record_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20))
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)
    failure: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    wake_at: Mapped[datetime | None]
    started_how: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    stopped_reason: Mapped[str | None] = mapped_column(Text)


class WorkflowStep(TenantKeyed, Base):
    """One line of an instance's log; insert-only (REQ-WF-023, -026)."""

    __tablename__ = "workflow_steps"
    __table_args__ = (
        CheckConstraint("seq >= 1", name="seq"),
        CheckConstraint("detail IS NULL OR jsonb_typeof(detail) = 'object'", name="detail_object"),
        ForeignKeyConstraint(
            ["tenant_id", "instance_id"],
            ["workflow_instances.tenant_id", "workflow_instances.id"],
            name="fk_workflow_steps_instance",
            ondelete="CASCADE",
        ),
    )

    instance_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(20))
    node: Mapped[str] = mapped_column(String(40))
    node_type: Mapped[str] = mapped_column(String(20))
    result: Mapped[str] = mapped_column(String(40))
    at: Mapped[datetime]
    actor_id: Mapped[uuid.UUID | None]
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class WorkflowJob(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Versioned, Base):
    """A bulk retry, cancel or migration of a workflow's instances (WP-048b S3; migration 0107).

    The worker runs it in batches, as the admin who asked, and keeps each instance's result.
    """

    __tablename__ = "workflow_jobs"
    __table_args__ = (
        CheckConstraint("kind IN ('retry', 'cancel', 'migrate')", name="kind_code"),
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="status_code"),
        CheckConstraint("cardinality(instance_ids) BETWEEN 1 AND 1000", name="instance_limit"),
        CheckConstraint("processed BETWEEN 0 AND total", name="processed_range"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_jobs_workflow",
            ondelete="RESTRICT",
        ),
        Index("ix_workflow_jobs_tenant_workflow_created", "tenant_id", "workflow_id", "created_at"),
        Index(
            "ix_workflow_jobs_tenant_pending",
            "tenant_id",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    workflow_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20))
    instance_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    dry_run: Mapped[bool] = mapped_column(Boolean, server_default="false")
    status: Mapped[str] = mapped_column(String(20))
    total: Mapped[int] = mapped_column(Integer)
    processed: Mapped[int] = mapped_column(Integer, server_default="0")
    done_count: Mapped[int] = mapped_column(Integer, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, server_default="0")
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class WorkflowTestRun(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Versioned, Base):
    """A test run of a workflow (WP-048b S3e; REQ-WF-022; migration 0107).

    Apart from instances: it never touches a record. Its facts are read once from a record, or
    sample values; its commands are shown and answered by hand; its clock is virtual.
    """

    __tablename__ = "workflow_test_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'waiting', 'failed', 'finished', 'cancelled')",
            name="status_code",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflows.tenant_id", "workflows.id"],
            name="fk_workflow_test_runs_workflow",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_workflow_test_runs_tenant_workflow_created",
            "tenant_id",
            "workflow_id",
            "created_at",
        ),
    )

    workflow_id: Mapped[uuid.UUID]
    record_type: Mapped[str] = mapped_column(String(20))
    record_id: Mapped[uuid.UUID | None]
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20))
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    pending: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    clock_at: Mapped[datetime]
    live_call: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
