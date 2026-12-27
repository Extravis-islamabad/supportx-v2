"""Worker metrics with OpenTelemetry (architecture.md §15; WP-007).

Instruments are named the OpenTelemetry way; a Prometheus exporter turns them into
`supportx_outbox_oldest_unpublished_age_seconds`, `supportx_relay_published_events_total`,
`supportx_consumer_lag`, `supportx_dlq_messages` and so on. Exporting is off by default
(`SUPPORTX_METRICS_EXPORTER=none`); `console` prints them every 15 s. The Prometheus scrape
endpoint arrives with the deployment work (WP-014). The same numbers are in every heartbeat, so
`make events-stats` and /ready show them today.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.metrics import CallbackOptions, Counter, Histogram, Meter, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    MetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource

from app import __version__
from app.core.config import Settings

METER_NAME = "supportx.events"


def build_meter_provider(settings: Settings) -> MeterProvider:
    """Meter provider for one worker process, exporting only if an exporter is configured."""
    readers: list[MetricReader] = []
    if settings.metrics_exporter == "console":
        readers.append(
            PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=15_000)
        )
    elif settings.metrics_exporter == "prometheus":
        # Collected on scrape into prometheus_client's registry, served by app.core.ops_server.
        readers.append(PrometheusMetricReader())
    return MeterProvider(
        metric_readers=readers,
        resource=Resource.create(
            {"service.name": settings.service_name, "service.version": __version__}
        ),
    )


@dataclass
class RelayMetrics:
    """What the relay reports."""

    published_total: int = 0
    duplicates_total: int = 0
    failed_total: int = 0
    purged_total: int = 0
    unrecognised_outages_total: int = 0
    oldest_unpublished_age_seconds: float = 0.0
    _published: Counter | None = field(default=None, init=False, repr=False)
    _failed: Counter | None = field(default=None, init=False, repr=False)
    _unrecognised: Counter | None = field(default=None, init=False, repr=False)

    def bind(self, meter: Meter) -> None:
        """Register the instruments (observable ones read the fields above)."""
        self._published = meter.create_counter(
            "supportx.relay.published_events", unit="{event}", description="Events published"
        )
        self._failed = meter.create_counter(
            "supportx.relay.publish_failures", unit="{event}", description="Failed publishes"
        )
        self._unrecognised = meter.create_counter(
            "supportx.relay.unrecognised_outages",
            unit="{error}",
            description=(
                "Errors the classifier did not know, ridden out because PostgreSQL did not "
                "answer (PLAT-flake-1): add the error_type to workers/resilience.py"
            ),
        )
        meter.create_observable_gauge(
            "supportx.outbox.oldest_unpublished_age",
            callbacks=[self._observe_age],
            unit="s",
            description="Age of the oldest event still waiting in the outbox (0 = none)",
        )

    def _observe_age(self, _options: CallbackOptions) -> Iterable[Observation]:
        yield Observation(self.oldest_unpublished_age_seconds)

    def published(self, count: int, duplicates: int) -> None:
        """A batch was acknowledged by JetStream."""
        self.published_total += count
        self.duplicates_total += duplicates
        if count and self._published is not None:
            self._published.add(count)

    def failed(self, count: int) -> None:
        """Publishing failed for `count` events (they stay in the outbox)."""
        self.failed_total += count
        if count and self._failed is not None:
            self._failed.add(count)

    def unrecognised_outage(self, error_type: str) -> None:
        """An unclassified error taken as a database outage after a probe (PLAT-flake-1)."""
        self.unrecognised_outages_total += 1
        if self._unrecognised is not None:
            self._unrecognised.add(1, {"error_type": error_type})

    def snapshot(self) -> dict[str, float | int]:
        """For the heartbeat."""
        return {
            "published_total": self.published_total,
            "duplicates_total": self.duplicates_total,
            "failed_total": self.failed_total,
            "purged_total": self.purged_total,
            "unrecognised_outages_total": self.unrecognised_outages_total,
            "oldest_unpublished_age_seconds": round(self.oldest_unpublished_age_seconds, 3),
        }


@dataclass
class ConsumerMetrics:
    """What the consumer worker reports, per consumer."""

    processed: dict[str, int] = field(default_factory=dict)
    duplicates: dict[str, int] = field(default_factory=dict)
    retried: dict[str, int] = field(default_factory=dict)
    dead_lettered: dict[str, int] = field(default_factory=dict)
    # ADR-055: events acknowledged without the handler because the tenant was read-only.
    skipped_read_only: dict[str, int] = field(default_factory=dict)
    lag: dict[str, int] = field(default_factory=dict)
    dlq_messages: int = 0
    _event_lag: Histogram | None = field(default=None, init=False, repr=False)

    def bind(self, meter: Meter) -> None:
        """Register the observable instruments."""
        # supportx_event_lag_seconds in Prometheus: occurrence to handling, per hop (rule c).
        self._event_lag = meter.create_histogram(
            "supportx.event.lag",
            unit="s",
            description="Time from an event's occurrence to its handling, by stage and consumer",
        )
        meter.create_observable_gauge(
            "supportx.consumer.lag",
            callbacks=[self._observe_lag],
            unit="{message}",
            description="Messages not yet acknowledged by the consumer (pending + in flight)",
        )
        meter.create_observable_gauge(
            "supportx.dlq.messages",
            callbacks=[self._observe_dlq],
            unit="{message}",
            description="Messages in the dead-letter stream",
        )
        meter.create_observable_counter(
            "supportx.consumer.processed_events",
            callbacks=[self._observe_processed],
            unit="{event}",
        )
        meter.create_observable_counter(
            "supportx.consumer.skipped_read_only_events",
            callbacks=[self._observe_skipped],
            unit="{event}",
            description="Events acknowledged without the handler: the tenant was read-only",
        )

    def event_lag(self, stage: str, consumer: str, seconds: float) -> None:
        """Record one first delivery's lag (no-op until bound to a meter)."""
        if self._event_lag is not None:
            self._event_lag.record(max(seconds, 0.0), {"stage": stage, "consumer": consumer})

    def _observe_lag(self, _options: CallbackOptions) -> Iterable[Observation]:
        for name, value in self.lag.items():
            yield Observation(value, {"consumer": name})

    def _observe_dlq(self, _options: CallbackOptions) -> Iterable[Observation]:
        yield Observation(self.dlq_messages)

    def _observe_processed(self, _options: CallbackOptions) -> Iterable[Observation]:
        for name, value in self.processed.items():
            yield Observation(value, {"consumer": name})

    def _observe_skipped(self, _options: CallbackOptions) -> Iterable[Observation]:
        for name, value in self.skipped_read_only.items():
            yield Observation(value, {"consumer": name})

    @staticmethod
    def bump(counter: dict[str, int], consumer: str) -> None:
        """Add one to a per-consumer counter."""
        counter[consumer] = counter.get(consumer, 0) + 1

    def snapshot(self) -> dict[str, object]:
        """For the heartbeat."""
        return {
            "processed": dict(self.processed),
            "duplicates_skipped": dict(self.duplicates),
            "retried": dict(self.retried),
            "dead_lettered": dict(self.dead_lettered),
            "skipped_read_only": dict(self.skipped_read_only),
            "lag": dict(self.lag),
            "dlq_messages": self.dlq_messages,
        }


@dataclass
class FanoutMetrics:
    """What the realtime fan-out worker reports (WP-011)."""

    events_total: int = 0
    publications_total: int = 0
    coalesced_total: int = 0
    deferred_total: int = 0
    dropped_total: int = 0
    revocations_total: int = 0
    failures_total: int = 0
    # Commit → handed to Centrifugo, seconds, for the most recent publications.
    recent_lag: list[float] = field(default_factory=list)
    _publications: Counter | None = field(default=None, init=False, repr=False)
    _coalesced: Counter | None = field(default=None, init=False, repr=False)
    _dropped: Counter | None = field(default=None, init=False, repr=False)
    _lag: Histogram | None = field(default=None, init=False, repr=False)

    LAG_WINDOW = 1000

    def bind(self, meter: Meter) -> None:
        """Register the instruments."""
        self._publications = meter.create_counter(
            "supportx.realtime.publications", unit="{message}", description="Messages published"
        )
        self._coalesced = meter.create_counter(
            "supportx.realtime.coalesced",
            unit="{message}",
            description="Messages merged into another one (bursts, rate limit)",
        )
        self._dropped = meter.create_counter(
            "supportx.realtime.dropped",
            unit="{message}",
            description="Messages given up after the tenant backlog limit (lists refreshed)",
        )
        self._lag = meter.create_histogram(
            "supportx.realtime.fanout_lag",
            unit="s",
            description="Time from the change's commit to its publication",
        )

    def published(self, count: int, lags: Iterable[float]) -> None:
        """`count` messages reached Centrifugo; `lags` per message."""
        self.publications_total += count
        if self._publications is not None and count:
            self._publications.add(count)
        for lag in lags:
            self.recent_lag.append(lag)
            if self._lag is not None:
                self._lag.record(lag)
        del self.recent_lag[: -self.LAG_WINDOW]

    def coalesced(self, count: int) -> None:
        """`count` messages were merged into others."""
        self.coalesced_total += count
        if self._coalesced is not None and count:
            self._coalesced.add(count)

    def dropped(self, count: int) -> None:
        """`count` messages were replaced by a list refresh (backlog limit)."""
        self.dropped_total += count
        if self._dropped is not None and count:
            self._dropped.add(count)

    def lag_percentiles(self) -> dict[str, float]:
        """p50/p95/p99 of the recent fan-out lag, in milliseconds."""
        if not self.recent_lag:
            return {}
        ordered = sorted(self.recent_lag)

        def pick(q: float) -> float:
            return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000, 1)

        return {"p50_ms": pick(0.5), "p95_ms": pick(0.95), "p99_ms": pick(0.99)}

    def snapshot(self) -> dict[str, object]:
        """For the heartbeat."""
        return {
            "events_total": self.events_total,
            "publications_total": self.publications_total,
            "coalesced_total": self.coalesced_total,
            "deferred_total": self.deferred_total,
            "dropped_total": self.dropped_total,
            "revocations_total": self.revocations_total,
            "failures_total": self.failures_total,
            "lag": self.lag_percentiles(),
        }


@dataclass
class SignInAddressMetrics:
    """The sign-in address job's failing tenants, reported by the consumer worker (WP-014b, D-190).

    The job is a short CronJob holding its own Keycloak credential, so it is never scraped (D-190);
    this long-running worker reads its health instead (identity_access's public
    `sign_in_address_job_health`: a count only) at most every `REFRESH_SECONDS`, and the scrape
    reads the cached value. WP-014b's alert rule fires on
    `supportx_sign_in_addresses_failing_tenants > 0`: tenants whose addresses failed to register
    `FAILING_AFTER` runs in a row (the same rule as the screens' `failing` flag). The other half
    of D-190's follow-up, failed Job runs, comes from Kubernetes' own Job status
    (kube-state-metrics, WP-014b A5) in the monitoring chart, not from here.
    Nothing is observed until the first read succeeds, so a worker that cannot read reports nothing
    rather than a false "0 failing".
    """

    failing_tenants: int | None = None

    REFRESH_SECONDS = 60.0

    def bind(self, meter: Meter) -> None:
        """Register the observable gauge (it reads the field above)."""
        meter.create_observable_gauge(
            "supportx.sign_in_addresses.failing_tenants",
            callbacks=[self._observe_failing],
            unit="{tenant}",
            description="Tenants whose sign-in addresses failed to register several runs in a row",
        )

    def update(self, failing_tenants: int) -> None:
        """A fresh read."""
        self.failing_tenants = failing_tenants

    def _observe_failing(self, _options: CallbackOptions) -> Iterable[Observation]:
        if self.failing_tenants is not None:
            yield Observation(self.failing_tenants)
