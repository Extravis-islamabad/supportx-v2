"""Event contracts of monitoring_integrations (WP-053 S6). IDs and codes only."""

import uuid
from typing import ClassVar, Literal

from app.shared.events import DomainEvent

ConnectionChange = Literal["added", "changed", "removed"]


class ConnectionChanged(DomainEvent):
    """A MonetX connection was added, changed or removed (never its token)."""

    event_type: ClassVar[str] = "monitoring_integrations.connection.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "monitoring_connection"

    connection_id: uuid.UUID
    change: ConnectionChange
    version: int


class TopologyRunChanged(DomainEvent):
    """A topology import started or finished: its state and counts, never device names."""

    event_type: ClassVar[str] = "monitoring_integrations.topology_run.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "monitoring_connection"

    connection_id: uuid.UUID
    run_id: uuid.UUID
    state: str
    created: int = 0
    updated: int = 0
    stale: int = 0
    ended: int = 0


class HealthChanged(DomainEvent):
    """A watched CI's health changed: the state code only (the coordinator's S6 condition 4)."""

    event_type: ClassVar[str] = "monitoring_integrations.health.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "cmdb_ci"

    ci_id: uuid.UUID
    state: str


class DeviceSeenChanged(DomainEvent):
    """A mapped device's topology state changed (seen, stale, ended): its CI's ID and the code.

    So a CI not seen in the last import says so on screen at once, before it retires (lane C's
    MonetX QA, 12-15); reaches the same channels as health.
    """

    event_type: ClassVar[str] = "monitoring_integrations.device.seen_changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "cmdb_ci"

    ci_id: uuid.UUID
    state: str


class ProblemHandled(DomainEvent):
    """A MonetX problem's version was handled (WP-053 S7a): IDs and the decision code only."""

    event_type: ClassVar[str] = "monitoring_integrations.problem.handled"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "monitoring_problem"

    connection_id: uuid.UUID
    problem_id: uuid.UUID
    version: int
    decision: str
    work_item_id: uuid.UUID | None = None


PolicyChange = Literal["added", "changed", "removed"]


class PolicyChanged(DomainEvent):
    """A connection's problem policy was added, changed or removed (never its rules' contents)."""

    event_type: ClassVar[str] = "monitoring_integrations.policy.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "monitoring_policy"

    connection_id: uuid.UUID
    policy_id: uuid.UUID
    change: PolicyChange
    enabled: bool
    version: int


EVENTS: tuple[type[DomainEvent], ...] = (
    ConnectionChanged,
    TopologyRunChanged,
    HealthChanged,
    DeviceSeenChanged,
    ProblemHandled,
    PolicyChanged,
)
