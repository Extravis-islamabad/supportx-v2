"""D-250: every process that makes outbound calls trusts the installation's CAs.

The API registers the trust loader at start (integrations' startup hook); the workers don't run
the API's hooks, so each one that makes outbound calls must register it itself. Otherwise that
process would trust only the system's CAs and fail against the bank's internal services.
"""

from pathlib import Path

import pytest

from app.modules import integrations

BACKEND = Path(__file__).resolve().parents[1]
# The workers that make outbound calls a tenant aims: mail, imports, webhooks, workflow webhooks.
OUTBOUND_WORKERS = ("workers/consumers/__main__.py", "workers/workflow_timers/__main__.py")


@pytest.mark.parametrize("path", OUTBOUND_WORKERS)
def test_each_outbound_worker_registers_the_trust_loader(path: str) -> None:
    text = (BACKEND / path).read_text()
    assert "integrations.register_trust(database)" in text, path


def test_the_api_registers_it_at_start() -> None:
    hooks = [hook.__name__ for hook in integrations.module.on_startup]
    assert "_register_trust" in hooks
