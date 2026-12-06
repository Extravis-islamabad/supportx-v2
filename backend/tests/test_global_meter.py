"""Global-meter counters reach /metrics once the process installs its provider (WP-014b).

Modules count through `opentelemetry.metrics.get_meter(...)` at import time. Before the fix no
process set a global provider, so those were proxies recording nothing and never scraped. Run in
a fresh interpreter: the global provider can be set once per process, and this one is shared.
"""

import subprocess
import sys
import textwrap

SCRIPT = textwrap.dedent(
    """
    from opentelemetry import metrics
    from opentelemetry.exporter.prometheus import PrometheusMetricReader
    from opentelemetry.sdk.metrics import MeterProvider
    from prometheus_client import REGISTRY, generate_latest

    from app.core.telemetry import install_global_meter_provider

    # As a module does at import, before any provider exists.
    early = metrics.get_meter("supportx.test").create_counter("supportx.test.early")
    provider = MeterProvider(metric_readers=[PrometheusMetricReader()])
    assert install_global_meter_provider(provider) is True
    assert install_global_meter_provider(MeterProvider()) is False  # the first one stays
    early.add(3)
    text = generate_latest(REGISTRY).decode()
    line = [x for x in text.splitlines() if x.startswith("supportx_test_early_total")]
    print(line[0] if line else "MISSING")
    """
)


def test_a_counter_made_before_the_install_is_scraped_after_it() -> None:
    done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-c", SCRIPT], capture_output=True, text=True, check=True, timeout=60
    )
    assert done.stdout.strip().endswith(" 3.0"), done.stdout + done.stderr
