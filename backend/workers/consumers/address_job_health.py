"""The sign-in address job's failing-tenants gauge, refreshed by the consumer worker (WP-014b).

The job runs as a short, credential-isolated CronJob that is never scraped (D-190); this loop
reads its health through identity_access's public service (a count only) every
`SignInAddressMetrics.REFRESH_SECONDS`, so scrapes read a cached value and never hit the database.
Failed Job runs come from Kubernetes' own Job status (kube-state-metrics, WP-014b A5), not here.
"""

import asyncio

from app.core.database import Database
from app.core.logging import get_logger
from app.modules.identity_access import sign_in_address_job_health
from workers import runtime
from workers.metrics import SignInAddressMetrics

log = get_logger("workers.consumers.address_job_health")


async def refresh(metrics: SignInAddressMetrics, database: Database) -> bool:
    """One read into `metrics`; False (value kept) when it failed."""
    try:
        health = await sign_in_address_job_health(database)
    except Exception as exc:  # noqa: BLE001 - a failed read keeps the last values; never stops the worker
        # The type only: a driver's message could carry the statement's parameters.
        log.warning("sign_in_address_health_failed", error_type=type(exc).__name__)
        return False
    metrics.update(health.failing_tenants)
    return True


async def watch(
    metrics: SignInAddressMetrics,
    database: Database,
    stop: asyncio.Event,
    every: float = SignInAddressMetrics.REFRESH_SECONDS,
) -> None:
    """Refresh until `stop`."""
    while not stop.is_set():
        await refresh(metrics, database)
        await runtime.pause(stop, every)
