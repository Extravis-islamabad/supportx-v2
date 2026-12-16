"""Transactional outbox (architecture.md §6.5; CLAUDE.md rule b; WP-007).

A service writes its business change and its event in ONE transaction:

    async with database.tenant_session(context) as session:     # one unit of work
        ticket.assignee_id = assignee
        await record_event(session, TicketAssigned(...), aggregate_id=ticket.id,
                           aggregate_version=ticket.version)
    # commit: both rows exist. Exception: neither does.

`record_event` only INSERTs a row into `outbox_events`; nothing in the API process talks to NATS
(an import-linter contract forbids `nats` in request code). The relay worker
(workers/outbox_relay) publishes committed rows to JetStream afterwards. A trigger on the table
sends `NOTIFY supportx_outbox` so the relay wakes at commit time; PostgreSQL delivers the
notification only if the transaction commits.

The application role may only INSERT here, and only rows of its own tenant (RLS): it cannot read,
change or delete any outbox row, its own tenant's included.
"""

import hashlib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, overload

from opentelemetry import propagate
from sqlalchemy import CheckConstraint, Index, Integer, PrimaryKeyConstraint, String, insert, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import SESSION_TENANT_KEY, TenantContextMissingError
from app.core.request_context import current_request_id
from app.core.tenancy import TenantContext
from app.shared.db.deferred import deferred
from app.shared.db.models import Base, TenantScoped, Timestamps
from app.shared.events.envelope import Actor, DomainEvent, EventEnvelope
from app.shared.events.registry import active_registry
from app.shared.ids import new_id

OUTBOX_TABLE = "outbox_events"
OUTBOX_CHANNEL = "supportx_outbox"
PROCESSED_TABLE = "processed_events"
CAUSE_KEY = "supportx_event_cause"  # session.info: the cause of events recorded in a block


class OutboxEvent(TenantScoped, Timestamps, Base):
    """One event waiting for (or already through) the relay. Append-only for the app."""

    __tablename__ = OUTBOX_TABLE

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, sort_order=-100)  # = event_id
    event_type: Mapped[str] = mapped_column(String(200))
    schema_version: Mapped[int] = mapped_column(Integer)
    aggregate_type: Mapped[str] = mapped_column(String(100))
    aggregate_id: Mapped[str] = mapped_column(String(128))
    envelope: Mapped[dict[str, Any]] = mapped_column(JSONB)
    published_at: Mapped[datetime | None]
    publish_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(1000))

    __table_args__ = (
        # The relay's work queue: only unpublished rows, in event-ID (creation) order.
        Index(
            "ix_outbox_events_unpublished",
            "id",
            postgresql_where=text("published_at IS NULL"),
        ),
        # The purge job's range scan.
        Index(
            "ix_outbox_events_published_at",
            "published_at",
            postgresql_where=text("published_at IS NOT NULL"),
        ),
        CheckConstraint("schema_version >= 1", name="schema_version_positive"),
    )


class ProcessedEvent(TenantScoped, Base):
    """Consumer `consumer` has applied event `event_id` (written in the handler's transaction)."""

    __tablename__ = PROCESSED_TABLE

    consumer: Mapped[str] = mapped_column(String(100))
    event_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
    # ADR-055 (0221): `skipped_read_only` = acknowledged without the handler, never replayed.
    outcome: Mapped[str] = mapped_column(String(30), server_default=text("'applied'"))
    event_type: Mapped[str | None] = mapped_column(String(200))  # kept for skipped events only

    # tenant_id leads the primary key (CLAUDE.md rule a: first column of every composite index).
    __table_args__ = (
        PrimaryKeyConstraint("tenant_id", "consumer", "event_id"),
        CheckConstraint("outcome IN ('applied', 'skipped_read_only')", name="outcome_code"),
    )


def _traceparent() -> str | None:
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier.get("traceparent")


@contextmanager
def caused_by(session: AsyncSession, cause_id: uuid.UUID) -> Iterator[None]:
    """Events recorded inside this block carry `cause_id` as their causation, unless given one.

    For a caller acting through another module's public services, which take no cause of their
    own: a workflow instance's commands (WP-048b, ADR-043 §6), so a trigger can tell the
    workflow's own changes from a person's. The previous cause comes back when the block ends.
    """
    previous = session.info.get(CAUSE_KEY)
    session.info[CAUSE_KEY] = cause_id
    try:
        yield
    finally:
        if previous is None:
            session.info.pop(CAUSE_KEY, None)
        else:
            session.info[CAUSE_KEY] = previous


_UNIQUE_VIOLATION = "23505"


def stable_event_id(tenant_id: uuid.UUID, key: str, at: datetime) -> uuid.UUID:
    """A deterministic event ID for an idempotent sweep (lane B's conditions on WP-062b).

    UUIDv7-shaped like every other event (CLAUDE.md §6; the relay drains in ID order): its
    timestamp bits are `at` (the business moment, e.g. a window's end), the rest a hash of the
    tenant and `key`, so the same fact in the same tenant always gets the same ID and two
    tenants never collide.
    """
    millis = int(at.timestamp() * 1000) & ((1 << 48) - 1)
    digest = int.from_bytes(hashlib.sha256(f"{tenant_id}:{key}".encode()).digest()[:10], "big")
    rand_a = digest >> 68  # 12 bits
    rand_b = digest & ((1 << 62) - 1)  # 62 bits
    value = (millis << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return uuid.UUID(int=value)


@overload
async def record_event(
    session: AsyncSession,
    event: DomainEvent,
    *,
    aggregate_id: uuid.UUID | str,
    aggregate_version: int | None = ...,
    actor: Actor | None = ...,
    causation_id: uuid.UUID | None = ...,
    correlation_id: str | None = ...,
    occurred_at: datetime | None = ...,
    event_id: None = ...,
) -> EventEnvelope: ...


@overload
async def record_event(
    session: AsyncSession,
    event: DomainEvent,
    *,
    aggregate_id: uuid.UUID | str,
    aggregate_version: int | None = ...,
    actor: Actor | None = ...,
    causation_id: uuid.UUID | None = ...,
    correlation_id: str | None = ...,
    occurred_at: datetime | None = ...,
    event_id: uuid.UUID,
) -> EventEnvelope | None: ...


async def record_event(  # noqa: PLR0913 - keyword-only envelope fields, most optional
    session: AsyncSession,
    event: DomainEvent,
    *,
    aggregate_id: uuid.UUID | str,
    aggregate_version: int | None = None,
    actor: Actor | None = None,
    causation_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
    occurred_at: datetime | None = None,
    event_id: uuid.UUID | None = None,
) -> EventEnvelope | None:
    """Add `event` to the outbox inside the session's current transaction.

    The tenant is the session's tenant (RLS rejects any other). The actor defaults to the
    session's user, or the emitting module as a system actor. Raises UnregisteredEventError for an
    event class no module registered, and TenantContextMissingError outside a tenant session.

    `event_id` is for idempotent sweeps only (a `stable_event_id`): written once, None when it was
    already there. A request path keeps new_id() and its Idempotency-Key.
    Such a write never goes through an import batch's buffer (app/shared/db/deferred.py): it is
    inserted at once, in its own savepoint, so its "already there" answer is known now.
    """
    active_registry().require(event)
    context = session.info.get(SESSION_TENANT_KEY)
    if not isinstance(context, TenantContext):
        msg = "events can only be recorded in a tenant session (Database.tenant_session)"
        raise TenantContextMissingError(msg)
    event_class = type(event)
    if causation_id is None and isinstance(session.info.get(CAUSE_KEY), uuid.UUID):
        causation_id = session.info[CAUSE_KEY]
    if actor is None:
        actor = (
            Actor.user(context.user_id)
            if context.user_id
            else Actor.system(event_class.event_type.split(".", 1)[0])
        )
    envelope = EventEnvelope(
        event_id=event_id or new_id(),
        event_type=event_class.event_type,
        schema_version=event_class.schema_version,
        tenant_id=context.tenant_id,
        actor=actor,
        occurred_at=occurred_at or datetime.now(UTC),
        aggregate_type=event_class.aggregate_type,
        aggregate_id=str(aggregate_id),
        aggregate_version=aggregate_version,
        correlation_id=correlation_id or current_request_id(),
        causation_id=causation_id,
        traceparent=_traceparent(),
        payload=event.model_dump(mode="json"),
    )
    values = {
        "id": envelope.event_id,
        "tenant_id": envelope.tenant_id,
        "event_type": envelope.event_type,
        "schema_version": envelope.schema_version,
        "aggregate_type": envelope.aggregate_type,
        "aggregate_id": envelope.aggregate_id,
        "envelope": envelope.model_dump(mode="json"),
    }
    if event_id is not None:
        # An idempotent sweep's event (`stable_event_id`): written once. A row already there (the
        # sweep ran before) is a no-op and the caller gets None. A plain INSERT in a savepoint,
        # its duplicate-key error the "already there": ON CONFLICT would need SELECT on the
        # table, which the app role never has. Only while that row is still in the outbox
        # (outbox_retention_hours): a sweep's look-back must stay below it.
        try:
            async with session.begin_nested():
                await session.execute(insert(OutboxEvent).values(**values))
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) != _UNIQUE_VIOLATION:
                raise
            return None
        return envelope
    if (buffer := deferred(session)) is not None:  # an import batch: one INSERT for all (step B)
        buffer.add_values(OutboxEvent.__table__, values)
        return envelope
    # Core INSERT without RETURNING: the app role has no SELECT on this table.
    await session.execute(insert(OutboxEvent).values(**values))
    return envelope
