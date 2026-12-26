"""Entitlement providers (WP-009).

Which one runs is configuration (SUPPORTX_ENTITLEMENT_PROVIDER), read in licensing/__init__.py
only; nothing else in the app knows which is active.

- `SubscriptionProvider`: the tenant's plan row in `tenant_subscriptions` (architecture.md §13.8;
  the control plane's data, cached per cell).
- `LicenceFileProvider`: one licence document for the whole installation (§13.2-13.5), verified
  by the licence core (infra/onprem.py, WP-013). Unsigned dev licences are accepted only in the
  dev and test profiles. A refused licence makes the installation read-only (D-212).
- `StaticProvider`: fixed entitlements per tenant, for tests.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.licensing.domain.catalogue import Edition, Feature, LimitKey
from app.modules.licensing.domain.entitlement import Entitlement, Term
from app.modules.licensing.domain.licence import (
    LicenceDocument,
    LicenceRejectedError,
    parse_licence,
)
from app.modules.licensing.infra.models import TenantSubscription
from app.modules.licensing.infra.onprem import CORE_ERROR, CORE_MISSING, is_unsigned
from app.modules.licensing.infra.stored_binding import StoredBinding
from app.modules.licensing.service.ports import InstallationCheck, LicenceVerifier

Clock = Callable[[], datetime]
log = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def subscription_entitlement(row: TenantSubscription) -> Entitlement:
    """Domain entitlement from a subscription row."""
    return Entitlement.build(
        Edition(row.edition),
        term=Term(
            starts_at=row.starts_at,
            expires_at=row.expires_at,
            maintenance_until=row.maintenance_until,
            grace_days=row.grace_days,
        ),
        extra_features=frozenset(Feature(f) for f in row.features),
        limit_overrides={LimitKey(k): v for k, v in row.limits.items()},
        suspended=row.status == "suspended",
    )


class SubscriptionProvider:
    """Reads `tenant_subscriptions` as the application role (RLS: own row only)."""

    cacheable = True

    def __init__(self, database: Database) -> None:
        self._database = database

    async def load(self, tenant_id: uuid.UUID, session: AsyncSession | None = None) -> Entitlement:
        """The tenant's plan, or no entitlement when it has no subscription row.

        Uses the caller's session when given (see the port), else a short session of its own.
        """
        if session is not None:
            return await self._read(session, tenant_id)
        async with self._database.tenant_session(TenantContext(tenant_id)) as own:
            return await self._read(own, tenant_id)

    @staticmethod
    async def _read(session: AsyncSession, tenant_id: uuid.UUID) -> Entitlement:
        row = await session.scalar(
            select(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id)
        )
        return Entitlement.none() if row is None else subscription_entitlement(row)


class DevLicenceVerifier:
    """Unsigned licences only, for tests that need no licence core (dev and test profiles)."""

    def __init__(self, *, allow_unsigned: bool) -> None:
        self._allow_unsigned = allow_unsigned

    def verify(self, raw: bytes) -> bytes:
        """Unsigned + allowed: the file itself. Anything else: refused."""
        if self._allow_unsigned and is_unsigned(raw):
            return raw
        raise LicenceRejectedError(reason=CORE_MISSING, detail="no licence core in this verifier")


class NoInstallationCheck:
    """Binding check that always holds.

    TODO(WP-013 S2b): hardware fingerprint v1 (3 of 5 components, §13.4), installation ID
    binding and the signed "last seen" clock-rollback check (§13.5), re-run every 15 minutes.
    """

    def degraded_since(self, document: LicenceDocument, now: datetime) -> datetime | None:
        """Never degraded."""
        del document, now
        return None


class LicenceFileProvider:
    """The installation's licence file, read and verified when the service starts.

    A refused licence never stops the service (D-212, overriding §13.6's "refuses to start"):
    `refusal` holds the stable reason, every tenant is read-only (`Entitlement.refused_licence`),
    and the licensing module logs it, writes a system log entry and reports it on /ready.
    """

    cacheable = False  # already in memory; every tenant of the installation shares it

    def __init__(  # noqa: PLR0913 - the file, its verifier and checks, keyword-only
        self,
        path: Path,
        *,
        verifier: LicenceVerifier,
        installation: InstallationCheck,
        clock: Clock = _utcnow,
        release_date: datetime | None = None,
        binding: StoredBinding | None = None,
    ) -> None:
        self._release_date = release_date
        self._binding = binding  # WP-013 S2b-3: the licence worker's stored decision
        self._stored_sha: str | None = None  # the stored licence last verified here
        self._path = path
        self._verifier = verifier
        self._installation = installation
        self._clock = clock
        self.document: LicenceDocument | None = None
        self.refusal: str | None = None
        self.reload()

    def _read(self) -> LicenceDocument:
        try:
            raw = self._path.read_bytes()
        except OSError as exc:
            raise LicenceRejectedError(reason="licence_unreadable", detail=str(self._path)) from exc
        return parse_licence(self._verifier.verify(raw))

    def reload(self) -> None:
        """Re-read and re-verify the file; a refusal makes the installation read-only.

        TODO(WP-013 S2b): call this every 15 minutes (§13.5) and after a licence import (§13.2),
        and record `licensing.entitlement.changed` (source "licence") when the result changed.
        """
        try:
            self.document, self.refusal = self._read(), None
        except LicenceRejectedError as exc:
            self.document, self.refusal = None, exc.reason
        except Exception as exc:  # noqa: BLE001 - D-212: no core failure may stop the start
            log.error("licence_core_error", error=type(exc).__name__)  # noqa: TRY400 - no trace
            self.document, self.refusal = None, CORE_ERROR

    async def prime(self) -> None:
        """Apply the stored licence before anything reads `refusal` (the start's log, /ready).

        An installation whose licence was imported (`supportx-install import-licence`) keeps it
        in the database, and often has no licence file mounted. The file then reads as
        `licence_unreadable`, and until the first `load` swapped in the stored licence every
        process logged that refusal, wrote it to each tenant's system log and showed /ready
        degraded, while running on the imported licence. A failed read changes nothing: the
        file's answer stands, and `load` tries again (D-212: never a refusal to start).
        """
        if self._binding is None:
            return
        try:
            current = await self._binding.current(self._clock())
        except Exception as exc:  # noqa: BLE001 - the start never fails on this read
            log.warning("licence_stored_unreadable_at_start", error=type(exc).__name__)
            return
        if current.document is not None:
            self._use_stored(current.document, current.document_sha256)

    async def load(self, tenant_id: uuid.UUID, session: AsyncSession | None = None) -> Entitlement:
        """The installation licence, with the grace clock started by a failing binding check."""
        del (
            tenant_id,
            session,
        )  # one licence per installation (see entitlements.md, "Limits on-prem")
        now = self._clock()
        current = await self._binding.current(now) if self._binding is not None else None
        if current is not None and current.document is not None:
            self._use_stored(current.document, current.document_sha256)
        if self.document is None:
            return Entitlement.refused_licence()
        entitlement = self.document.entitlement
        if self._release_date is not None and not entitlement.upgrade_allowed(self._release_date):
            # §13.5 at run time, not only in the pre-upgrade hook (lane C's #833 review).
            entitlement = replace(entitlement, maintenance_expired=True)
        since = self._installation.degraded_since(self.document, now)
        if current is not None:
            applied = current.applied
            if applied.read_only:
                entitlement = replace(entitlement, binding_reasons=applied.reasons)
            if applied.degraded_since is not None:
                since = min(since, applied.degraded_since) if since else applied.degraded_since
        return entitlement if since is None else replace(entitlement, degraded_since=since)

    def _use_stored(self, document: bytes, sha256: str | None) -> None:
        """The stored licence wins over the file; verified again only when it changed."""
        if sha256 is not None and sha256 == self._stored_sha:
            return
        try:
            self.document, self.refusal = parse_licence(self._verifier.verify(document)), None
        except LicenceRejectedError as exc:
            self.document, self.refusal = None, exc.reason
        except Exception as exc:  # noqa: BLE001 - D-212: no core failure may stop the service
            log.error("licence_core_error", error=type(exc).__name__)  # noqa: TRY400 - no trace
            self.document, self.refusal = None, CORE_ERROR
        self._stored_sha = sha256


class StaticProvider:
    """Fixed entitlements for tests; tenants not listed get `default`."""

    cacheable = True

    def __init__(
        self,
        entitlements: Mapping[uuid.UUID, Entitlement] | None = None,
        default: Entitlement | None = None,
    ) -> None:
        self.entitlements = dict(entitlements or {})
        self.default = default or Entitlement.none()
        self.loads = 0

    async def load(self, tenant_id: uuid.UUID, session: AsyncSession | None = None) -> Entitlement:
        """The configured entitlement."""
        del session
        self.loads += 1
        return self.entitlements.get(tenant_id, self.default)
