"""Durable JetStream pull consumers for module-declared handlers (architecture.md §6.5; WP-007).

For every message:

1. Parse the envelope. Not an envelope at all → straight to the dead-letter stream (retrying a
   malformed message cannot help).
2. Transactional consumer: open a tenant session for the event's tenant (SET LOCAL
   app.tenant_id, as for an API request), claim (consumer, event_id) in processed_events, run the
   handler, commit. Claim already present → the event was applied before: skip the handler.
3. Success → ack. Failure → nak with exponential backoff; on attempt `max_attempts` → publish the
   message with the error to the dead-letter stream, then terminate it here.

Read-only licences (ADR-055, D-201): a consumer declared `when_read_only=Skip(category)` does not
run its handler for a tenant whose licence does not allow writes. The event is claimed with the
outcome `skipped_read_only`, recorded in the system log (coalesced), acknowledged and never
replayed: replaying a days-old "ticket updated" after restore would act on a world that moved on.
A redelivery finds the claim and is a duplicate, as for an applied event. Grace still runs.

A crash between commit and ack is harmless: the redelivery finds the claim and is acked without
running the handler again. A crash before commit rolls back the claim and the effects together,
and the redelivery (after ack_wait) runs the handler again from scratch.

Ordering: one runner processes its messages one at a time, in stream order. A retried message is
redelivered after its backoff, so messages behind it may be processed first: consumers must not
assume order across retries (docs/architecture/events.md, "Ordering").
"""

import asyncio
import contextlib
from datetime import UTC, datetime
from typing import Literal

import nats.errors
import structlog
from nats.aio.msg import Msg
from nats.js import JetStreamContext, api
from opentelemetry import propagate, trace
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.shared.events import BusNames, ConsumerSpec, EventEnvelope, claim
from app.shared.tenants import Skip, SkippedEvent, record_skipped_event, write_state
from workers.event_lag import note_lag
from workers.metrics import ConsumerMetrics
from workers.resilience import Connectivity, Dependency, database_reachable, unavailable

log = get_logger(__name__)
tracer = trace.get_tracer("supportx.consumers")

FETCH_BATCH = 64
FETCH_TIMEOUT_SECONDS = 1.0
MAX_ACK_PENDING = 1000
ERROR_HEADER_LIMIT = 500
Handled = Literal["applied", "duplicate", "skipped_read_only"]


class RetryPolicy:
    """Exponential backoff: initial, 2x, 4x ... capped; dead letter after `max_attempts`."""

    def __init__(self, *, max_attempts: int, initial: float, maximum: float) -> None:
        self.max_attempts = max_attempts
        self.initial = initial
        self.maximum = maximum

    def delay(self, attempt: int) -> float:
        """Seconds to wait before delivery number `attempt + 1`."""
        return float(min(self.initial * 2 ** max(attempt - 1, 0), self.maximum))

    def exhausted(self, attempt: int) -> bool:
        """Whether delivery number `attempt` was the last one allowed."""
        return attempt >= self.max_attempts

    @classmethod
    def from_settings(cls, settings: Settings, spec: ConsumerSpec) -> "RetryPolicy":
        """Settings defaults, overridden per consumer."""
        return cls(
            max_attempts=spec.max_attempts or settings.consumer_max_attempts,
            initial=settings.consumer_backoff_initial_seconds,
            maximum=settings.consumer_backoff_max_seconds,
        )


def _one_line(text: str, limit: int = ERROR_HEADER_LIMIT) -> str:
    return " ".join(text.split())[:limit]


class ConsumerRunner:
    """Runs one ConsumerSpec as a durable pull consumer."""

    def __init__(  # noqa: PLR0913 - collaborators injected for testability
        self,
        spec: ConsumerSpec,
        *,
        js: JetStreamContext,
        names: BusNames,
        database: Database | None,
        retry: RetryPolicy,
        ack_wait: float,
        metrics: ConsumerMetrics | None = None,
        connectivity: Connectivity | None = None,
    ) -> None:
        if spec.transactional and database is None:
            msg = f"consumer {spec.name} is transactional but no database is configured"
            raise RuntimeError(msg)
        self.spec = spec
        self.js = js
        self.names = names
        self.database = database
        self.retry = retry
        self.ack_wait = spec.ack_wait_seconds or ack_wait
        self.metrics = metrics or ConsumerMetrics()
        self.connectivity = connectivity or Connectivity(give_up_after=float("inf"))
        self._subscription: JetStreamContext.PullSubscription | None = None
        self._stop = asyncio.Event()  # the run's stop; also ends a wait for a dependency

    @property
    def name(self) -> str:
        """Durable consumer name."""
        return self.spec.name

    def config(self) -> api.ConsumerConfig:
        """The durable consumer as declared in code."""
        filters = [self.names.event_filter(p) for p in self.spec.event_types]
        filters.append(self.names.replay_filter(self.spec.name))
        return api.ConsumerConfig(
            name=self.spec.name,
            durable_name=self.spec.name,
            description=f"SupportX consumer {self.spec.name}",
            deliver_policy=(
                api.DeliverPolicy.NEW if self.spec.deliver_from == "new" else api.DeliverPolicy.ALL
            ),
            ack_policy=api.AckPolicy.EXPLICIT,
            ack_wait=self.ack_wait,
            # Unlimited on the server: this runner counts attempts and dead-letters itself, so a
            # message is never silently dropped by max_deliver.
            max_deliver=-1,
            max_ack_pending=MAX_ACK_PENDING,
            filter_subjects=filters,
        )

    async def ensure(self) -> None:
        """Create the durable consumer, or update it to the declared configuration."""
        await self.js.add_consumer(self.names.events_stream, self.config())

    async def subscribe(self) -> None:
        """Bind to the durable consumer (after ensure())."""
        self._subscription = await self.js.pull_subscribe_bind(
            durable=self.spec.name, stream=self.names.events_stream
        )

    async def run(self, stop: asyncio.Event) -> None:
        """Fetch and handle messages until `stop` is set, riding out NATS and database restarts."""
        self._stop = stop
        while self._subscription is None and not stop.is_set():
            try:
                await self.ensure()
                await self.subscribe()
            except (nats.errors.Error, OSError) as exc:
                self.connectivity.down("bus", exc)
                await self.connectivity.wait("bus", stop)
        if stop.is_set():
            return
        subscription = self._subscription
        if subscription is None:  # pragma: no cover - subscribe() just set it
            raise RuntimeError
        log.info("consumer_started", consumer=self.name)
        while not stop.is_set():
            try:
                messages = await subscription.fetch(FETCH_BATCH, timeout=FETCH_TIMEOUT_SECONDS)
            except (nats.errors.TimeoutError, TimeoutError):
                continue
            except (nats.errors.Error, OSError) as exc:
                log.warning("consumer_fetch_failed", consumer=self.name, exc_info=True)
                self.connectivity.down("bus", exc)
                await self.connectivity.wait("bus", stop)
                continue
            self.connectivity.up("bus")
            for message in messages:
                try:
                    await self.handle(message)
                except (nats.errors.Error, OSError) as exc:
                    # Acknowledging failed: NATS is away. The message comes back after ack_wait,
                    # finds its claim (if it was applied) and is acknowledged then.
                    self.connectivity.down("bus", exc)
                    break
        with contextlib.suppress(nats.errors.Error):
            await subscription.unsubscribe()
        self._subscription = None  # a later run() binds afresh

    async def handle(self, message: Msg) -> None:
        """Process one delivery: ack, nak with backoff, or dead-letter."""
        attempt = message.metadata.num_delivered or 1
        try:
            envelope = EventEnvelope.from_json(message.data)
        except ValidationError as exc:
            await self.dead_letter(message, None, exc, attempt)
            return
        # Every log line while handling names the event and carries the request that caused it
        # (the outbox stores that request's ID as `correlation_id`), so API and worker lines join
        # on `request_id` (engineering-practices audit, worker logging). Restored afterwards.
        with structlog.contextvars.bound_contextvars(
            request_id=envelope.correlation_id,
            event_id=str(envelope.event_id),
            tenant_id=str(envelope.tenant_id),
        ):
            await self._handle(message, envelope, attempt)

    async def _handle(self, message: Msg, envelope: EventEnvelope, attempt: int) -> None:
        if attempt == 1:  # a retry is late on purpose (backoff): only first deliveries count
            self.metrics.event_lag("consumer", self.name, note_lag("consumer", self.name, envelope))
        try:
            with tracer.start_as_current_span(
                f"consume {envelope.event_type}",
                context=propagate.extract({"traceparent": envelope.traceparent or ""}),
                attributes={
                    "supportx.consumer": self.name,
                    "supportx.event_id": str(envelope.event_id),
                },
            ):
                handled = await self._process_through_outages(message, envelope)
        except Exception as exc:  # noqa: BLE001 - any handler failure is retried, then dead-lettered
            if self.retry.exhausted(attempt):
                await self.dead_letter(message, envelope, exc, attempt)
            else:
                ConsumerMetrics.bump(self.metrics.retried, self.name)
                delay = self.retry.delay(attempt)
                log.warning(
                    "event_handler_failed",
                    consumer=self.name,
                    event_id=str(envelope.event_id),
                    event_type=envelope.event_type,
                    attempt=attempt,
                    retry_in_seconds=delay,
                    error_type=type(exc).__name__,
                )
                await message.nak(delay=delay)
            return
        await self.before_ack(envelope)
        await message.ack()
        counter = {
            "applied": self.metrics.processed,
            "duplicate": self.metrics.duplicates,
            "skipped_read_only": self.metrics.skipped_read_only,
        }[handled]
        ConsumerMetrics.bump(counter, self.name)

    async def _away(self, error: BaseException) -> Dependency | None:
        """The dependency a failure came from, if it is away (asks the database if unsure)."""
        found = unavailable(error)
        if found is not None or self.database is None:
            return found
        if isinstance(error, (OSError, TimeoutError)) and not await database_reachable(
            self.database.engine
        ):
            return "database"
        return None

    async def _process_through_outages(self, message: Msg, envelope: EventEnvelope) -> Handled:
        """`process`, retried while the database or the bus is away (never counted as attempts).

        The message is held meanwhile ("in progress" keeps JetStream from redelivering it), so
        an outage never moves an event towards the dead-letter stream. Ordinary failures go
        back to `handle`, which retries and dead-letters them as before.
        """
        while True:
            try:
                handled = await self.outcome(envelope)
            except Exception as exc:
                dependency = await self._away(exc)
                if dependency is None or self._stop.is_set():
                    raise
                self.connectivity.down(dependency, exc)
                with contextlib.suppress(nats.errors.Error, OSError):
                    await message.in_progress()
                await self.connectivity.wait(dependency, self._stop)
                continue
            self.connectivity.up("database")
            return handled

    async def process(self, envelope: EventEnvelope) -> bool:
        """Run the handler once in effect. False when the event was already processed."""
        return await self.outcome(envelope) != "duplicate"

    async def outcome(self, envelope: EventEnvelope) -> Handled:
        """`process`, saying whether the event was applied, a duplicate or skipped (read-only)."""
        if self.spec.accepts is not None and not self.spec.accepts(envelope):
            return "applied"
        if not self.spec.transactional or self.database is None:
            await self.spec.handler(envelope, None)
            return "applied"
        policy = self.spec.when_read_only
        async with self.database.tenant_session(TenantContext(envelope.tenant_id)) as session:
            if isinstance(policy, Skip):
                state = await write_state(envelope.tenant_id, session)
                if not state.writable:
                    return await self._skip(session, envelope, policy, state.state)
            if not await claim(session, self.name, envelope):
                return "duplicate"
            await self.spec.handler(envelope, session)
        return "applied"

    async def _skip(
        self, session: AsyncSession, envelope: EventEnvelope, policy: Skip, state: str | None
    ) -> Handled:
        """Claim as skipped and record it, in one transaction; the handler is never called."""
        if not await claim(session, self.name, envelope, outcome="skipped_read_only"):
            return "duplicate"
        await record_skipped_event(
            session,
            SkippedEvent(
                consumer=self.name,
                event_id=envelope.event_id,
                event_type=envelope.event_type,
                category=policy.category,
                state=state,
            ),
        )
        return "skipped_read_only"

    async def before_ack(self, envelope: EventEnvelope) -> None:
        """Hook between commit and ack. Tests crash here."""

    async def dead_letter(
        self, message: Msg, envelope: EventEnvelope | None, error: Exception, attempt: int
    ) -> None:
        """Park the message in the DLQ with the error, then stop redelivering it."""
        tenant = envelope.tenant_id if envelope else "unknown"
        event_type = envelope.event_type if envelope else "unknown.unknown.unknown"
        headers = {
            # Same original message → same DLQ ID: a crash after this publish cannot park it twice.
            "Nats-Msg-Id": f"{self.name}:{message.metadata.sequence.stream}",
            "Supportx-Consumer": self.name,
            "Supportx-Original-Subject": message.subject,
            "Supportx-Attempts": str(attempt),
            "Supportx-Error-Type": type(error).__name__,
            "Supportx-Error": _one_line(str(error)) or type(error).__name__,
            "Supportx-Failed-At": datetime.now(UTC).isoformat(),
        }
        await self.js.publish(
            self.names.dlq_subject(self.name, tenant, event_type),
            message.data,
            stream=self.names.dlq_stream,
            headers=headers,
        )
        await message.term()
        ConsumerMetrics.bump(self.metrics.dead_lettered, self.name)
        log.error(
            "event_dead_lettered",
            consumer=self.name,
            event_id=str(envelope.event_id) if envelope else None,
            event_type=event_type,
            attempts=attempt,
            error_type=type(error).__name__,
        )

    async def refresh_lag(self) -> int | None:
        """Pending + unacknowledged messages for this consumer, from the server."""
        try:
            info = await self.js.consumer_info(self.names.events_stream, self.name)
        except (nats.errors.Error, OSError):
            return None
        lag = int((info.num_pending or 0) + (info.num_ack_pending or 0))
        self.metrics.lag[self.name] = lag
        return lag
