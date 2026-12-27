"""Receiving's and approvals' registrations are in place once the API app is built (lane C).

Receiving and PO approvals refuse (fail closed) when work_items' approvals engine or assets'
licence receiver is missing; both are registered at import, and the purchase order kind with the
engine (a money kind, B2). Checked in a FRESH interpreter (lane C's #1008
review): in a full run an earlier test has usually imported every module already, so an
in-process check could pass for the wrong reason. Receiving is API-only today; a worker that
ever receives must pass this same check.
"""

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
CHECK = """
from app.main import create_app
from app.modules.procurement import licence_receiver
from app.modules.procurement.service import approvals_port
from app.modules.work_items.service import subject_approvals
from conftest import make_settings

create_app(make_settings())
assert approvals_port.engine_or_none() is not None, "work_items did not register the engine"
assert "purchase_order" in subject_approvals._KINDS, "the purchase order kind is not registered"
assert subject_approvals._KINDS["purchase_order"].policy.money, "purchase orders must be money"
assert licence_receiver() is not None, "assets did not register its licence receiver"
"""


def test_the_api_app_registers_the_approvers_lookup_and_the_licence_receiver() -> None:
    done = subprocess.run(  # noqa: S603 - this interpreter, our own fixed code
        [sys.executable, "-c", CHECK],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
