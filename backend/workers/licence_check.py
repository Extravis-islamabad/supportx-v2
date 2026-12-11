"""`python -m workers.licence_check [--once | --import <file>]`: the on-prem licence check (S2b-3).

Runs in the licence worker's pod, whose ServiceAccount alone may read the installation key and
patch the seal (lane C's option A); the chart runs it (S2b-4). Every 15 minutes, and once at
start: the check decides the licence state, records it and its changes, writes the seal after the
commit and tells each tenant (app/modules/licensing/service/licence_check.py). Several copies are
safe: an advisory lock lets one check at a time. `--once` runs one check and exits (in tests).
`--import <file>` imports a licence (D-212: also while read-only), then checks once; its answer
is one JSON line on stdout, a refusal too (`{"error": code}`, exit 1). A failing check never
stops the loop and never changes the state by itself:
the last decision stands until a check can run (D-212: read-only, never a lock-out).
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import configure_logging, get_logger
from app.modules.licensing import (
    LICENCE_CHECK_EVERY_SECONDS,
    LicenceImportRefused,
    import_licence,
    run_licence_check,
)
from workers.runtime import start_ops, stop_ops

log = get_logger("workers.licence_check")
UNTIL_ACTIVATED_SECONDS = 30  # "skipped": not activated yet (or another runner held the lock)


async def main(once: bool) -> int:  # noqa: FBT001 - the CLI's one flag
    """The loop (or one check); the exit status."""
    settings = Settings.load(service_name="supportx-licence-check")
    configure_logging(settings)
    database = Database.from_settings(settings)
    if database is None:
        log.error("licence_check_no_database")
        return 1
    # The Deployment's probes (S2b-4): /healthz while the loop runs, /readyz after the first check
    # was tried, a failed one too (a failed check changes nothing; it is no reason to restart).
    checked = asyncio.Event()
    ops = None if once else await start_ops(settings, ready=checked.is_set)
    try:
        while True:
            outcome = "failed"
            try:
                outcome = await run_licence_check(database, settings, now=datetime.now(UTC))
                log.info("licence_check_done", outcome=outcome)
            except Exception as error:  # noqa: BLE001 - the loop outlives one failed check
                log.error("licence_check_failed", error=type(error).__name__)  # noqa: TRY400 - no trace
                if once:
                    return 1
            if once:
                return 0
            checked.set()
            # Until the installation is activated (the post-install hook), check again soon: the
            # first check writes the last-seen seal a licence import needs (rehearsal 12-12:
            # imported within the first 15 minutes, the licence was `clock_missing`, read-only).
            waiting = outcome == "skipped"
            await asyncio.sleep(UNTIL_ACTIVATED_SECONDS if waiting else LICENCE_CHECK_EVERY_SECONDS)
    finally:
        await database.dispose()
        await stop_ops(ops)


async def import_file(raw: bytes | None) -> int:
    """Import one licence (None: unreadable) and check once; one JSON line on stdout."""
    settings = Settings.load(service_name="supportx-licence-check")
    configure_logging(settings)
    database = Database.from_settings(settings)
    if database is None:
        print(json.dumps({"error": "no_database"}))  # noqa: T201 - the CLI's answer
        return 1
    if raw is None:
        await database.dispose()
        print(json.dumps({"error": "licence_unreadable"}))  # noqa: T201 - the CLI's answer
        return 1
    try:
        answer = await import_licence(database, settings, raw, now=datetime.now(UTC))
    except LicenceImportRefused as refused:
        print(json.dumps({"error": str(refused)}))  # noqa: T201 - the CLI's answer
        return 1
    finally:
        await database.dispose()
    print(json.dumps(answer, sort_keys=True))  # noqa: T201 - the CLI's answer
    return 0


def _read(path: str) -> bytes | None:
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m workers.licence_check")
    chosen = parser.add_mutually_exclusive_group()
    chosen.add_argument("--once", action="store_true", help="one check, then exit")
    chosen.add_argument("--import", dest="licence", metavar="FILE", help="import a licence")
    options = parser.parse_args()
    if options.licence is not None:
        sys.exit(asyncio.run(import_file(_read(options.licence))))
    sys.exit(asyncio.run(main(once=options.once)))
