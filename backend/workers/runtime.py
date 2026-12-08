"""Process plumbing shared by the worker entry points (settings, logging, signals, metrics)."""

import asyncio
import contextlib
import signal
from collections.abc import Awaitable, Callable

from opentelemetry.metrics import Meter
from opentelemetry.sdk.metrics import MeterProvider

from app.core.config import Settings
from app.core.logging import configure_logging, get_logger
from app.core.ops_server import OpsServer
from app.core.telemetry import install_global_meter_provider
from workers.metrics import METER_NAME, build_meter_provider
from workers.resilience import WorkerUnrecoverable

log = get_logger(__name__)


def load_settings(service_name: str) -> Settings:
    """Settings from the environment / backend/.env, named after this worker."""
    settings = Settings.load(service_name=service_name)
    configure_logging(settings)
    return settings


def meter(settings: Settings) -> tuple[MeterProvider, Meter]:
    """Meter provider for this process, and the events meter."""
    provider = build_meter_provider(settings)
    # The app modules this worker runs count through the global meter: make it this provider,
    # so those counters reach the worker's /metrics too (WP-014b; they were silent no-ops).
    install_global_meter_provider(provider)
    return provider, provider.get_meter(METER_NAME)


async def start_ops(settings: Settings, ready: Callable[[], bool]) -> OpsServer | None:
    """With Prometheus export on: /metrics, /healthz and /readyz on the internal metrics port.

    Started before the worker connects anywhere, so liveness holds during a slow start while
    readiness waits for `ready()` (WP-014: Kubernetes probes and scraping).
    """
    if settings.metrics_exporter != "prometheus":
        return None
    server = OpsServer(settings.metrics_host, settings.metrics_port, ready=ready)
    await server.start()
    return server


async def stop_ops(server: OpsServer | None) -> None:
    """Stop the operations endpoint if one was started."""
    if server is not None:
        await server.stop()


async def pause(stop: asyncio.Event, seconds: float) -> None:
    """Sleep `seconds`, or less if `stop` is set meanwhile."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), seconds)


def run(main: Callable[[asyncio.Event], Awaitable[None]]) -> int:
    """Run `main(stop)` until it returns; SIGINT/SIGTERM set `stop` for a clean shutdown.

    Exit code 1 when the worker gave up on a dependency (WorkerUnrecoverable) or failed in any
    other way, so the orchestrator restarts it: a worker never lingers doing nothing.
    """

    async def _runner() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await main(stop)

    try:
        asyncio.run(_runner())
    except WorkerUnrecoverable as exc:
        log.error("worker_gave_up", reason=str(exc))  # noqa: TRY400 - expected, no traceback
        return 1
    except Exception:
        log.exception("worker_failed")
        return 1
    log.info("worker_stopped")
    return 0
