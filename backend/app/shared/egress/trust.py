"""A tenant's trusted certificates for every outbound connection (D-250, Haider 12-25).

An admin uploads their organisation's internal CA certificates; every outbound connection made for
that tenant then trusts them **as well as** the system's public CAs, never instead of them, and
never another tenant's (one tenant's CA must never let it intercept another's connections). There
is no "skip certificate checks" anywhere: a connection still needs a valid chain and host name.

The certificates live in the module that owns them (integrations, `trusted_certificates`); this
module only reads them through the loader that module registers at start (`set_loader`), so the
shared code never touches a module's table (§6.1). Each process keeps a tenant's bundle for at
most TTL_SECONDS; the process that changes the list drops it at once (`forget`), and the others
follow within the TTL.
"""

import asyncio
import ssl
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog

# The trusted CA certificates for a tenant's connections (None: the installation's own, such as
# its mail sender) as one PEM bundle, or None when there are none.
Loader = Callable[[uuid.UUID | None], Awaitable[str | None]]

TTL_SECONDS = 60.0

_loader: Loader | None = None
_cache: dict[uuid.UUID | None, tuple[float, str | None]] = {}
_lock = asyncio.Lock()
_failing = False  # the loader failed last time: warn once per failure, never once per call
log = structlog.get_logger(__name__)


def set_loader(loader: Loader | None) -> None:
    """The owning module's reader of a tenant's bundle (None: no tenant trusts anything extra)."""
    global _loader, _failing  # noqa: PLW0603 - one process-wide registration, set at start
    _loader = loader
    _failing = False
    _cache.clear()


def forget() -> None:
    """Drop every cached bundle: the list just changed (installation-wide, so all of them)."""
    _cache.clear()


async def bundle(
    tenant_id: uuid.UUID | None, *, clock: Callable[[], float] = time.monotonic
) -> str | None:
    """The trusted CA bundle (PEM) for a tenant's connections, cached for TTL_SECONDS.

    `tenant_id` None: the installation's own connections (its mail sender). Installation-wide
    first (D-250), so today every tenant gets the installation's list; None when there is none.
    """
    if _loader is None:
        return None
    now = clock()
    cached = _cache.get(tenant_id)
    if cached is not None and now - cached[0] < TTL_SECONDS:
        return cached[1]
    async with _lock:
        cached = _cache.get(tenant_id)
        if cached is not None and now - cached[0] < TTL_SECONDS:
            return cached[1]
        try:
            found = await _loader(tenant_id)
        except Exception as exc:  # noqa: BLE001 - any loader failure (the database, mostly)
            # Never fail every outbound connection and mail send because the list can't be read
            # (lane A's #1103 review): keep the last good bundle, else the system CAs only, and
            # try again after the TTL.
            kept = cached[1] if cached is not None else None
            _cache[tenant_id] = (now, kept)
            _warn_once(exc, kept is not None)
            return kept
        _recovered()
        _cache[tenant_id] = (now, found or None)
        return found or None


def _warn_once(exc: Exception, kept: bool) -> None:  # noqa: FBT001 - one fact, logged
    global _failing  # noqa: PLW0603 - the process's one failure flag
    if not _failing:
        log.warning("trusted_certificates_unreadable", error=type(exc).__name__, kept_last=kept)
    _failing = True


def _recovered() -> None:
    global _failing  # noqa: PLW0603 - the process's one failure flag
    if _failing:
        log.info("trusted_certificates_readable_again")
    _failing = False


def context(extra_pem: str | None = None) -> ssl.SSLContext:
    """The TLS rules every outbound connection follows, trusting `extra_pem` beside the system's.

    TLS 1.2 at least, the host name checked, a certificate required: the same as without extra
    trust. The extra certificates are added to the system store, never in place of it.
    """
    made = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    made.check_hostname = True
    made.verify_mode = ssl.CERT_REQUIRED
    if extra_pem:
        made.load_verify_locations(cadata=extra_pem)
    return made


async def tenant_context(tenant_id: uuid.UUID | None) -> ssl.SSLContext:
    """`context` with the tenant's trusted certificates: for clients that open their own socket.

    SMTP, IMAP and syslog over TLS build their connections themselves; they take this instead of
    `ssl.create_default_context()` so they trust exactly what the egress client does.
    """
    return context(await bundle(tenant_id))
