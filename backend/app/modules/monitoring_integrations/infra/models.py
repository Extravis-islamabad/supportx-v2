"""MonetX connections, topology runs, mapped devices and links (WP-053 S6; migration 0207).

All tenant-scoped with RLS. A connection's API token is never here: `secret_ref` points into
integrations' connector secrets store. A device's CI is the CMDB's, by ID only (rule e).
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
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.models import (
    Actors,
    Base,
    TenantEntity,
    TenantScoped,
    Timestamps,
    UuidPrimaryKey,
)


class MonitoringConnection(TenantEntity):
    """One MonetX the tenant reads health and topology from (REQ-INT-040)."""

    __tablename__ = "monitoring_connections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_monitoring_connections_tenant_id_id"),
        CheckConstraint("kind IN ('monetx')", name="kind_code"),
        CheckConstraint("jsonb_typeof(device_kinds) = 'object'", name="device_kinds_object"),
        CheckConstraint("jsonb_typeof(link_kinds) = 'object'", name="link_kinds_object"),
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="name_length"),
        Index(
            "uq_monitoring_connections_name",
            "tenant_id",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    kind: Mapped[str] = mapped_column(String(20), server_default="monetx")
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(500))
    secret_ref: Mapped[uuid.UUID | None]
    tls: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    site_map: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # The admin's MonetX kind maps (0252): empty means the built-in map; next import only.
    device_kinds: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    link_kinds: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_run_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None] = mapped_column(String(60))
    # S7a (0208): the webhook's signing secret, and the one before it during a rotation (both
    # in integrations' secret store; references only). The catch-up's cursor and its last read.
    webhook_secret_ref: Mapped[uuid.UUID | None]
    webhook_previous_ref: Mapped[uuid.UUID | None]
    webhook_previous_until: Mapped[datetime | None]
    problems_cursor: Mapped[str | None] = mapped_column(String(200))
    problems_read_at: Mapped[datetime | None]
    # REQ-INT-047 (0228): links to the same item in MonetX, set by the admin; None shows none.
    problem_url_template: Mapped[str | None] = mapped_column(String(1000))
    device_url_template: Mapped[str | None] = mapped_column(String(1000))


def _connection_fk(table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", "connection_id"],
        ["monitoring_connections.tenant_id", "monitoring_connections.id"],
        name=f"fk_{table}_connection",
    )


class TopologyRun(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """One topology import of a connection: what it did, by counts, and why it failed (a code)."""

    __tablename__ = "monitoring_topology_runs"
    __table_args__ = (
        _connection_fk("monitoring_topology_runs"),
        CheckConstraint("state IN ('running', 'done', 'failed')", name="state_code"),
        Index(
            "ix_monitoring_topology_runs_tenant_connection",
            "tenant_id",
            "connection_id",
            "started_at",
        ),
    )

    connection_id: Mapped[uuid.UUID]
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    state: Mapped[str] = mapped_column(String(20), server_default="running")
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    error_code: Mapped[str | None] = mapped_column(String(60))


class MonitoredDevice(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A MonetX device a connection mapped to a CI; stale after 1 missed run, ended after 3."""

    __tablename__ = "monitoring_devices"
    __table_args__ = (
        _connection_fk("monitoring_devices"),
        CheckConstraint("state IN ('seen', 'stale', 'ended')", name="state_code"),
        CheckConstraint("missed_runs >= 0", name="missed_runs"),
        Index(
            "uq_monitoring_devices_external",
            "tenant_id",
            "connection_id",
            "external_id",
            unique=True,
        ),
        Index("ix_monitoring_devices_tenant_ci", "tenant_id", "ci_id"),
    )

    connection_id: Mapped[uuid.UUID]
    external_id: Mapped[str] = mapped_column(String(200))
    ci_id: Mapped[uuid.UUID]
    state: Mapped[str] = mapped_column(String(20), server_default="seen")
    missed_runs: Mapped[int] = mapped_column(Integer, server_default="0")
    last_seen_at: Mapped[datetime | None]
    health: Mapped[str | None] = mapped_column(String(20))
    health_since: Mapped[datetime | None]
    host_group: Mapped[str | None] = mapped_column(String(200))  # MonetX's group (S7a, 0208)
    # When the import ended the CI (0252): the state it had and the CI version the end made, so a
    # returning device restores it only if nobody changed the state since; else `seen_again_at`.
    pre_end_state_id: Mapped[uuid.UUID | None]
    ended_version: Mapped[int | None] = mapped_column(Integer)
    seen_again_at: Mapped[datetime | None]


class MonitoredLink(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A relationship the import made (so a hand-made one is never removed).

    Stale after 1 missed import, ended after 3, like a device (0252); never deleted, so a link
    that comes back restores the same relationship.
    """

    __tablename__ = "monitoring_links"
    __table_args__ = (
        _connection_fk("monitoring_links"),
        CheckConstraint("state IN ('seen', 'stale', 'ended')", name="state_code"),
        CheckConstraint("missed_runs >= 0", name="missed_runs"),
        Index(
            "uq_monitoring_links_external",
            "tenant_id",
            "connection_id",
            "external_id",
            unique=True,
        ),
    )

    connection_id: Mapped[uuid.UUID]
    external_id: Mapped[str] = mapped_column(String(400))
    relationship_id: Mapped[uuid.UUID]
    state: Mapped[str] = mapped_column(String(20), server_default="seen")
    missed_runs: Mapped[int] = mapped_column(Integer, server_default="0")
    last_seen_at: Mapped[datetime | None]


class MonitoringPolicy(TenantEntity):
    """A connection's rules for making incidents of its problems (S7a; `monitoring.manage`).

    `rules` holds codes and IDs only (`domain.problems.rule_problems` checks them on save). The
    incident is made as `service_account_id` (lane A's entry point), whose rights are checked
    when the policy is enabled.
    """

    __tablename__ = "monitoring_policies"
    __table_args__ = (
        _connection_fk("monitoring_policies"),
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="name_length"),
        Index(
            "uq_monitoring_policies_connection",
            "tenant_id",
            "connection_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    connection_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(String(120))
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    service_account_id: Mapped[uuid.UUID | None]
    default_requester_id: Mapped[uuid.UUID | None]
    # INT-045 (0227): the incident's site when no MonetX group maps to one. organization's site,
    # by ID only (rule e): checked on save, dropped on the incident if gone since.
    default_site_id: Mapped[uuid.UUID | None]


class MonitoringProblem(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """One MonetX problem, as SupportX handled it (IDs and codes only; never its title).

    One row per (connection, external ID) for life: the last version handled, MonetX's state and
    severity codes, the devices' IDs, the incident (by ID; work items' record) and the decision.
    """

    __tablename__ = "monitoring_problems"
    __table_args__ = (
        _connection_fk("monitoring_problems"),
        CheckConstraint("state IN ('open', 'updated', 'recovered')", name="state_code"),
        CheckConstraint(
            "severity IN ('critical', 'major', 'minor', 'warning')", name="severity_code"
        ),
        CheckConstraint("decision ~ '^[a-z][a-z_]*$'", name="decision_code"),
        CheckConstraint("version >= 0", name="version_positive"),
        Index(
            "uq_monitoring_problems_external",
            "tenant_id",
            "connection_id",
            "external_id",
            unique=True,
        ),
        Index("ix_monitoring_problems_tenant_seen", "tenant_id", "connection_id", "seen_at"),
    )

    connection_id: Mapped[uuid.UUID]
    external_id: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(20))
    category: Mapped[str | None] = mapped_column(String(60))
    device_ids: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    groups: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    work_item_id: Mapped[uuid.UUID | None]
    decision: Mapped[str] = mapped_column(String(40))
    refusal_code: Mapped[str | None] = mapped_column(String(60))
    opened_at: Mapped[datetime | None]
    seen_at: Mapped[datetime]
