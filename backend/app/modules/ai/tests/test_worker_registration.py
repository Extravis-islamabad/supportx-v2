"""The consumers worker knows every index source without the API's startup hooks (2026-12-03).

The worker runs the hourly re-embed sweep but never the API's startup, so a source registered
only at startup was never backfilled: on the shared stack the index held 67 incident rows and no
knowledge article at all.
"""

import subprocess
import sys

CHECK = (
    "import app.modules.ai, app.modules.work_items;"
    "from app.modules.ai.service import embeddings;"
    "print(sorted(embeddings._LISTERS))"
)


def test_importing_the_modules_registers_every_backfill_source() -> None:
    # A fresh interpreter: as the worker starts, with no FastAPI app and no startup hook run.
    out = subprocess.run(  # noqa: S603 - this interpreter and a fixed string, no outside input
        [sys.executable, "-c", CHECK], capture_output=True, text=True, check=True
    ).stdout
    assert "kb_article" in out, out
    assert "incident" in out, out
