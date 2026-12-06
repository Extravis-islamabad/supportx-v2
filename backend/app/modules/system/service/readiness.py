"""Readiness service: runs every dependency probe concurrently with a hard timeout."""

import asyncio
import time
from collections.abc import Sequence

from prometheus_client import Gauge

from app.core.logging import get_logger
from app.modules.system.domain.readiness import (
    CheckResult,
    CheckStatus,
    DependencyProbe,
    FailureReason,
    ProbeFailedError,
    ReadinessReport,
)

log = get_logger(__name__)

# supportx_ready_degraded{dependency}: 1 while an informational check fails, 0 once it passes.
# WP-014b's alert rules fire on `supportx_ready_degraded{dependency="keycloak"} == 1` for 5 min
# (ADR-051: Keycloak down stops new sign-ins only, so /ready stays 200 and nothing else pages);
# the event workers' rows back the "event delivery stalled" alert. Set where the report is built
# (every /ready call: the kubelet's readiness probe keeps it fresh), never by scraping /ready.
# The label is a probe's fixed name from code (keycloak, outbox_relay, event_consumers,
# realtime_fanout, malware_signatures, session_keys): bounded, never request data.
# prometheus_client directly (D-023): the API's OpenTelemetry meter provider belongs to its app
# instance, and the scrape endpoint serves this default registry (app/core/ops_server.py).
READY_DEGRADED = Gauge(
    "supportx_ready_degraded",
    "1 while an informational readiness check (ADR-051) fails, by dependency; 0 once it passes",
    ["dependency"],
)


class ReadinessService:
    """Checks the backing services this process needs before it may receive traffic."""

    def __init__(
        self,
        probes: Sequence[DependencyProbe],
        *,
        not_configured: Sequence[str] = (),
        informational: Sequence[DependencyProbe] = (),
        timeout: float,
    ) -> None:
        self._probes = tuple(probes)
        self._not_configured = tuple(not_configured)
        self._informational = tuple(informational)
        self._timeout = timeout

    async def check(self) -> ReadinessReport:
        """Run all probes at once; total time is bounded by the timeout, not their sum."""
        results = await asyncio.gather(
            *(self._run(probe) for probe in self._probes),
            *(self._run(probe, critical=False) for probe in self._informational),
        )
        missing = [CheckResult(name, CheckStatus.NOT_CONFIGURED) for name in self._not_configured]
        report = ReadinessReport.of([*results, *missing])
        degraded = set(report.degraded)
        for name, result in report.checks.items():
            if not result.critical:
                READY_DEGRADED.labels(dependency=name).set(1 if name in degraded else 0)
        return report

    async def _run(self, probe: DependencyProbe, *, critical: bool = True) -> CheckResult:
        started = time.perf_counter()
        reason: FailureReason | None = None
        try:
            # Outer bound in case a client library ignores its own timeout.
            async with asyncio.timeout(self._timeout + 0.5):
                await probe.check(self._timeout)
        except TimeoutError:
            reason = FailureReason.TIMEOUT
        except ProbeFailedError as exc:
            reason = exc.reason
        except OSError:
            reason = FailureReason.UNREACHABLE
        except Exception:  # any probe failure means "not ready", never a 500
            reason = FailureReason.ERROR
            log.warning("readiness_probe_error", dependency=probe.name, exc_info=True)
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        if reason is not None:
            log.warning("readiness_probe_failed", dependency=probe.name, reason=reason.value)
            return CheckResult(probe.name, CheckStatus.FAILED, latency_ms, reason, critical)
        return CheckResult(probe.name, CheckStatus.OK, latency_ms, critical=critical)
