"""`python -m workers.licence_check [--once]`: the on-prem licence check (WP-013 S2b-3).

Runs in the licence worker's pod, whose ServiceAccount alone may read the installation key and
patch the seal (lane C's option A); the chart runs it (S2b-4). Every 15 minutes, and once at
start: the check decides the licence state, records it and its changes, writes the seal after the
commit and tells each tenant (app/modules/licensing/service/licence_check.py). Several copies are
safe: an advisory lock lets one check at a time. `--once` runs one check and exits (after an
import, and in tests). A failing check never stops the loop and never changes the state by itself:
the last decision stands until a check can run (D-212: read-only, never a lock-out).
"""

import asyncio
import sys
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import configure_logging, get_logger
from app.modules.licensing import LICENCE_CHECK_EVERY_SECONDS, run_licence_check

log = get_logger("workers.licence_check")


async def main(once: bool) -> int:  # noqa: FBT001 - the CLI's one flag
    """The loop (or one check); the exit status."""
    settings = Settings.load(service_name="supportx-licence-check")
    configure_logging(settings)
    database = Database.from_settings(settings)
    if database is None:
        log.error("licence_check_no_database")
        return 1
    try:
        while True:
            try:
                outcome = await run_licence_check(database, settings, now=datetime.now(UTC))
                log.info("licence_check_done", outcome=outcome)
            except Exception as error:  # noqa: BLE001 - the loop outlives one failed check
                log.error("licence_check_failed", error=type(error).__name__)  # noqa: TRY400 - no trace
                if once:
                    return 1
            if once:
                return 0
            await asyncio.sleep(LICENCE_CHECK_EVERY_SECONDS)
    finally:
        await database.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main("--once" in sys.argv[1:])))
