"""The loaded virus signatures' version and build date, for the security overview (D-220).

The answer comes from clamd's own VERSION (the loaded daily database's number and build date,
never a file's modified time), asked with a short timeout and cached per process for a minute,
so opening the overview never waits on the scanner or asks it every time (lane B's conditions).
It never raises: no scanner, no answer or an answer with no date are states of their own.
"""

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.core.logging import get_logger
from app.shared.files.infra.scanner import ScannerUnavailableError
from app.shared.files.service.core import FileServices

ASK_TIMEOUT_SECONDS = 2.0
CACHE_SECONDS = 60.0


class SignatureState(StrEnum):
    """What the overview can say about the signatures."""

    LOADED = "loaded"  # a version and its build date
    UNKNOWN = "unknown"  # clamd answered, but with no date to judge by
    # No scanner set up, not yet started (an offline site before its first load: clamd is not
    # listening until then) or not answering: from here these look the same, so one state.
    NOT_ANSWERING = "not_answering"


@dataclass(frozen=True)
class SignatureStatus:
    """The signatures as clamd reports them, with the platform's two ages (days)."""

    state: SignatureState
    version: int | None
    built_at: datetime | None
    warn_days: int
    critical_days: int


_cache: dict[int, tuple[float, SignatureStatus]] = {}
log = get_logger(__name__)


async def signature_status(services: FileServices) -> SignatureStatus:
    """The loaded signatures, asked at most once a minute per scanner (never raises)."""
    key = id(services.scanner)
    now = time.monotonic()
    cached = _cache.get(key)
    if cached is not None and now - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        found = await _ask(services)
    except Exception as error:  # noqa: BLE001 - the overview never breaks on its scanner (#897)
        # The type only (lane B): a scanner bug is seen, never hidden as "not answering" for good,
        # and no message text (it could carry an address or a path).
        log.warning("signature_status_failed", error_type=type(error).__name__)
        found = SignatureStatus(
            SignatureState.NOT_ANSWERING,
            None,
            None,
            services.signature_max_age.days,
            services.signature_critical_age.days,
        )
    _cache[key] = (now, found)
    return found


def forget() -> None:
    """Tests: drop the cached answers."""
    _cache.clear()


async def _ask(services: FileServices) -> SignatureStatus:
    warn = services.signature_max_age.days
    critical = services.signature_critical_age.days
    if not services.scanner.available:
        return SignatureStatus(SignatureState.NOT_ANSWERING, None, None, warn, critical)
    try:
        version = await asyncio.wait_for(services.scanner.version(), ASK_TIMEOUT_SECONDS)
    except (ScannerUnavailableError, TimeoutError):
        return SignatureStatus(SignatureState.NOT_ANSWERING, None, None, warn, critical)
    if version.signature_date is None:
        return SignatureStatus(SignatureState.UNKNOWN, version.signatures, None, warn, critical)
    return SignatureStatus(
        SignatureState.LOADED, version.signatures, version.signature_date, warn, critical
    )
