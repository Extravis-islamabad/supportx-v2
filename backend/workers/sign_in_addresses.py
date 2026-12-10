"""`python -m workers.sign_in_addresses <deploy|cron>`: register tenant sign-in addresses (D-190).

One short run, then exit: a Helm post-install/post-upgrade hook Job (`deploy`, which also records
the clients' settings baseline) and a CronJob every 2 minutes (`cron`). It is the only process
that writes tenant addresses to Keycloak; no long-running pod holds that credential (D-190).

The pod gets its own database role's URL (`supportx_addresses`: definers and its run table only)
and the sign-in client settings, plus `supportx-addresses`' private key as a read-only file
(`SUPPORTX_SIGN_IN_ADDRESSES_KEY_FILE`; it signs a client assertion, no shared secret exists). It
gets none of the API's other secrets, so this process checks only what it needs. Exit status:
0 for `unchanged` or `applied`; 1 otherwise, so Kubernetes counts the failed Job too.
"""

import asyncio
import os
import socket
import sys
import time
from typing import Self

import asyncpg
from pydantic import model_validator

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import configure_logging, get_logger
from app.modules.identity_access import SIGN_IN_ADDRESS_JOB_MODES, run_sign_in_address_job

log = get_logger("workers.sign_in_addresses")
KEY_FILE_ENV = "SUPPORTX_SIGN_IN_ADDRESSES_KEY_FILE"
OK_OUTCOMES = frozenset({"unchanged", "applied"})
DEPLOY_WAIT_SECONDS = 480.0  # inside the hook Job's 600 s deadline
DEPLOY_RETRY_SECONDS = 15.0
# A database not up yet (an install without `helm --wait`, or a slow start; lane A, #869 run
# 48463691779): the deploy run waits for it as it waits for Keycloak, within the same deadline.
# Only a connection that was never made (lane C's review of #884): a wrong password, a missing key
# file or a failing query is never waited on; it fails at once.
NOT_CONNECTED = (
    ConnectionError,  # refused, reset, aborted
    socket.gaierror,  # the database's name does not resolve yet
    TimeoutError,
    asyncpg.CannotConnectNowError,  # PostgreSQL still starting
    asyncpg.TooManyConnectionsError,
)


class AddressJobSettings(Settings):
    """The app's settings, checking only what this job needs (never the API's other secrets)."""

    @model_validator(mode="after")
    def _production_requires_backing_services(self) -> Self:
        if self.profile == "production":
            missing = [n for n in ("database_url", "oidc_issuer") if getattr(self, n) is None]
            if missing:
                names = ", ".join(f"SUPPORTX_{m.upper()}" for m in missing)
                msg = f"the sign-in address job requires: {names}"
                raise ValueError(msg)
        return self


def not_connected(error: BaseException) -> bool:
    """Whether the error, or what it wraps (`orig`, a cause), is a connection never made.

    A re-run after a drop mid-run is safe: the job reads Keycloak and the database afresh and
    writes only what differs, so running it again changes nothing that was already right.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, NOT_CONNECTED):
            return True
        wrapped = getattr(current, "orig", None)
        current = wrapped if isinstance(wrapped, BaseException) else current.__cause__
    return False


async def main(mode: str) -> int:
    """One run; the exit status."""
    settings = AddressJobSettings.load(service_name="supportx-sign-in-addresses")
    configure_logging(settings)
    database = Database.from_settings(settings)
    if database is None:
        log.error("sign_in_addresses_no_database")
        return 1
    deadline = time.monotonic() + DEPLOY_WAIT_SECONDS
    try:
        while True:
            try:
                result = await run_sign_in_address_job(
                    database, settings, os.environ.get(KEY_FILE_ENV), mode=mode
                )
            except Exception as error:
                if mode != "deploy" or time.monotonic() >= deadline or not not_connected(error):
                    raise  # cron, a deploy past its wait, and every other error fail loudly
                log.warning("sign_in_addresses_database_not_ready", error=type(error).__name__)
                await asyncio.sleep(DEPLOY_RETRY_SECONDS)
                continue
            not_set_up = result.details.get("reason") == "not_configured"  # REASON_NOT_CONFIGURED
            if mode == "deploy" and not_set_up:
                # An install without the secret yet: never block the upgrade; every waiting
                # tenant's screen says "not set up" until it exists.
                return 0
            waiting = mode == "deploy" and result.outcome == "failed"
            if not waiting or time.monotonic() >= deadline:
                break
            # The deploy run waits for Keycloak and the realm Job's client (each try recorded).
            await asyncio.sleep(DEPLOY_RETRY_SECONDS)
    finally:
        await database.dispose()
    return 0 if result.outcome in OK_OUTCOMES else 1


if __name__ == "__main__":
    chosen = sys.argv[1] if len(sys.argv) > 1 else "cron"
    if chosen not in SIGN_IN_ADDRESS_JOB_MODES:
        sys.stderr.write("usage: python -m workers.sign_in_addresses <deploy|cron>\n")
        sys.exit(2)
    sys.exit(asyncio.run(main(chosen)))
