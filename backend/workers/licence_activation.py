"""`python -m workers.licence_activation <init|rebind|request>`: activate an on-prem install.

WP-013 S2b-2 (D-213, D-214). One short run in the licence worker's pod, which alone may read
the installation key Secret (lane C's option A). `supportx-install activate` runs it there:

- `init`: makes the installation key and records the installation (a re-run resumes safely);
- `rebind`: after a lost keystore, once the operator deleted `installation.key` (deployment.md);
- `request`: prints the signed activation request for Extravis (licence-draft's input).

The answer is one JSON line on stdout, a refusal too (`{"error": "<code>"}`, exit status 1, or 2
for an unknown command): logs go to stderr, so the installer reads stdout alone. The key never
leaves the pod and is never printed or logged.
"""

import asyncio
import json
import sys
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import configure_logging, get_logger
from app.modules.licensing import ACTIVATION_COMMANDS, ActivationError, run_activation

log = get_logger("workers.licence_activation")


async def main(command: str) -> int:
    """One command; the exit status."""
    if command not in ACTIVATION_COMMANDS:
        print(json.dumps({"error": "unknown_command"}))  # noqa: T201 - the CLI's answer
        return 2
    settings = Settings.load(service_name="supportx-licence-activation")
    configure_logging(settings)
    database = Database.from_settings(settings)
    if database is None:
        print(json.dumps({"error": "no_database"}))  # noqa: T201 - the CLI's answer
        return 1
    try:
        async with database.platform_session() as session:
            answer = await run_activation(session, command, now=datetime.now(UTC))
    except ActivationError as refused:
        log.warning("licence_activation_refused", command=command, code=str(refused))
        print(json.dumps({"error": str(refused)}))  # noqa: T201 - the CLI's answer
        return 1
    finally:
        await database.dispose()
    print(json.dumps(answer, sort_keys=True))  # noqa: T201 - the CLI's answer
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
