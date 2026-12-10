"""The licence check (WP-013 S2b-3; D-212, D-213; lane C's conditions on the design, 12-11).

Runs in the licence worker every 15 minutes and after an import: the only process that may read
the installation key (option A). It decides the installation's licence state and records it; the
API processes read that decision and the verified licence, and the clock decides the end date.

`check` does steps 1-7 inside the caller's transaction and returns what to do after the commit:

1. **One runner** (condition 3): a transaction-level advisory lock on a fixed licensing key; when
   another worker holds it, nothing is done.
2. Read the installation record, the licence state, the seal Secret, the key and the cluster.
3. **The licence:** the stored document (it wins over the mounted file), verified by the core.
   **Anti-rollback first** (condition 2): its stamp, built from the verified payload, against the
   seal's stamp: an older document is `licence_rolled_back`, never honoured, whoever wrote it.
4. The core's verdict (the clock seals, the cluster fingerprint, the binding), then the keystore
   rules (`decide`: the seal gone, the key not the recorded one).
5. **Transitions only** (lane C's note 1 on #882): against the STORED last decision, so a worker
   restart never announces a still-true reason twice; each to the platform audit chain.
6. The decision, and the installation's last-seen seal and mismatch clock, to the database.
7. Returned: the seal to write AFTER the commit (condition 1: a crash in between leaves the seal
   older than the database, harmless; never newer, which would read as a rollback), and whether
   screens must update (the caller announces it per tenant after the commit).
"""

import hashlib
import json
import os
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Protocol, cast

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.licensing.domain.binding import (
    CoreVerdict,
    Decision,
    State,
    Transition,
    changed,
    decide,
    transitions,
)
from app.modules.licensing.domain.licence_order import LicenceStamp, rolled_back
from app.modules.licensing.events import EntitlementChanged
from app.modules.licensing.infra import installation, kube, licence_state, onprem
from app.modules.licensing.infra.cluster import ClusterRead, read_cluster_uid
from app.modules.licensing.infra.keystore import KeyRead, ReadError, Seal, SealRead, SecretStore
from app.modules.licensing.service.activation import KEY_SECRET_ENV, SEAL_SECRET_ENV
from app.shared.events import record_event
from app.shared.tenants import Keep, declare, each_tenant

log = get_logger(__name__)

LOCK_KEY = 0x53584C4943454E43  # "SXLICENC": the licence check's advisory lock (condition 3)
ROLLED_BACK = "licence_rolled_back"
REFUSED_PREFIX = "licence_"  # the core's refusal codes are reasons as they are (labelled)


class Keystore(Protocol):
    """The keystore's surface the check uses (infra/keystore.py SecretStore)."""

    async def read_key(self) -> KeyRead: ...  # noqa: D102 - SecretStore's contract
    async def read_seal(self) -> SealRead: ...  # noqa: D102 - SecretStore's contract
    async def write_seal(self, seal: Seal) -> ReadError | None: ...  # noqa: D102 - its contract


class Core(Protocol):
    """The licence core's surface the check uses (core v0.2.0's stub)."""

    @property
    def LicenceError(self) -> type[Exception]: ...  # noqa: D102, N802 - the stub's class

    def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> Any: ...  # noqa: ANN401, D102 - the stub's Licence
    def cluster_fingerprint(  # noqa: D102 - the stub's contract
        self, salt: str, cluster_uid: str | None
    ) -> dict[str, str | None]: ...
    def check_clock(  # noqa: D102 - the stub's contract
        self, public: bytes, now: int, seals: Sequence[str | None], *, activated: bool
    ) -> tuple[str, int | None]: ...
    def seal_last_seen(self, secret: bytes, unix: int) -> str: ...  # noqa: D102 - the stub's contract


@dataclass(frozen=True)
class Ports:
    """What the check reads beyond the database."""

    store: Keystore
    read_cluster: Callable[[], Awaitable[ClusterRead]]
    core: Core
    file_document: Callable[[], bytes | None]  # the mounted licence file (bootstrap, break-glass)


@dataclass(frozen=True)
class Outcome:
    """What the check decided, and what to do after the caller commits."""

    decision: Decision
    transitions: list[Transition]
    announce: bool  # state or reasons moved: every tenant's screens must update
    seal: Seal  # to write after the commit (condition 1)


def stamp_of(payload: str, document: bytes) -> LicenceStamp:
    """The order stamp of a VERIFIED licence: from the payload the core vouched for only."""
    data: Mapping[str, Any] = json.loads(payload)
    supersedes = data.get("supersedes")
    return LicenceStamp(
        issued=date.fromisoformat(str(data["issued_at"])[:10]),
        licence_id=str(data["licence_id"]),
        sha256=hashlib.sha256(document).hexdigest(),
        supersedes=str(supersedes) if supersedes else None,
    )


def _public_key(secret: bytes) -> bytes:
    signer = Ed25519PrivateKey.from_private_bytes(secret)
    return signer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


async def _locked(session: AsyncSession) -> bool:
    found = await session.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK_KEY})
    return bool(found)


async def check(session: AsyncSession, ports: Ports, *, now: datetime) -> Outcome | None:
    """Steps 1-7 in the caller's transaction; None when not activated or another runner holds it."""
    if not await _locked(session):
        return None  # another worker is checking (condition 3)
    record = await installation.read(session)
    if record is None:
        return None  # not activated yet: the API reads the mounted file as before
    stored = await licence_state.read(session) or licence_state.LicenceState()
    seal_read = await ports.store.read_seal()
    key_read = await ports.store.read_key()
    cluster = await ports.read_cluster()
    seal = seal_read.seal
    unix = int(now.timestamp())
    installation_id = str(record.installation_id)

    reasons: list[str] = []
    accepted_stamp: LicenceStamp | None = None
    licence: Any = None
    raw = stored.document if stored.document is not None else ports.file_document()
    if raw is None:
        reasons.append("licence_missing")
    else:
        try:
            licence = ports.core.verify(raw)
        except ports.core.LicenceError as refused:
            reasons.append(str(refused.args[0]) if refused.args else "licence_refused")
        else:
            stamp = stamp_of(licence.payload, raw)
            kept = LicenceStamp.parse(seal.stamp) if seal and seal.stamp else None
            if rolled_back(kept, stamp):
                # Never honoured, whoever wrote it (condition 2): read-only at once.
                reasons.append(ROLLED_BACK)
                licence = None
            else:
                accepted_stamp = stamp

    fingerprint = ports.core.cluster_fingerprint(installation_id, cluster.uid)
    if licence is not None:
        clock, _ = ports.core.check_clock(
            record.public_key,
            unix,
            [record.last_seen, seal.last_seen if seal else None],
            activated=True,
        )
        mismatch = int(record.mismatch_since.timestamp()) if record.mismatch_since else None
        status = licence.evaluate(
            now=unix,
            installation_id=installation_id,
            fingerprint=fingerprint,
            mismatch_since=mismatch,
            clock=clock,
        )
        verdict = CoreVerdict(State(status.state), tuple(status.reasons), status.grace_ends)
    else:
        verdict = CoreVerdict(State.READ_ONLY, tuple(reasons))  # D-212: read-only, never locked

    key_matches = None if key_read.key is None else _public_key(key_read.key) == record.public_key
    decision = decide(
        verdict,
        activated=True,
        seal_error=seal_read.error,
        cluster_hash=fingerprint.get("cluster_uid"),
        key_matches=key_matches,
    )
    previous = (
        Decision(State(stored.last_state), stored.last_reasons) if stored.last_state else None
    )
    found = transitions(
        previous,
        decision,
        installation_id=installation_id,
        activated_cluster_hash=record.cluster_uid_hash,
    )
    head: int | None = None
    for transition in found:
        head = await append_licensing(session, transition.code, transition.details)
    await licence_state.put_decision(session, decision.state.value, decision.reasons)

    last_seen = ports.core.seal_last_seen(key_read.key, unix) if key_read.key is not None else None
    unverified = "cluster_unverified" in decision.reasons
    mismatch_since = (record.mismatch_since or now) if unverified else None
    await installation.record(
        session,
        replace(record, last_seen=last_seen or record.last_seen, mismatch_since=mismatch_since),
    )
    return Outcome(
        decision=decision,
        transitions=found,
        announce=changed(previous, decision),
        seal=Seal(
            last_seen=last_seen,
            chain_head=str(head) if head is not None else None,
            stamp=accepted_stamp.text() if accepted_stamp is not None else None,
        ),
    )


async def append_licensing(session: AsyncSession, code: str, details: Mapping[str, str]) -> int:
    """One licensing entry in the platform audit chain (0238's definer); its sequence number."""
    found = await session.scalar(
        text("SELECT platform_audit_licensing_append(:code, CAST(:details AS jsonb))"),
        {"code": code, "details": json.dumps(dict(details), sort_keys=True)},
    )
    return int(found)


def decided_event_id(decided_at: datetime, tenant_id: uuid.UUID) -> uuid.UUID:
    """The per-tenant announcement's ID, derived from the decision (lane C).

    A re-send is then the same event to every idempotent consumer.
    """
    return uuid.uuid5(uuid.NAMESPACE_URL, f"supportx:licence:{decided_at.isoformat()}:{tenant_id}")


ANNOUNCE = "licensing__licence_check"
# Every tenant is told, read-only ones most of all: the change may BE their read-only state.
ANNOUNCE_WHEN_READ_ONLY = Keep("ADR-055: the read-only state itself is announced")
declare(ANNOUNCE, ANNOUNCE_WHEN_READ_ONLY)


async def announce(database: Database, decided_at: datetime) -> int:
    """`licensing.entitlement.changed` in each tenant's outbox (lane C, condition 5).

    One event per tenant, each in that tenant's own transaction (rule b, RLS), after the decision
    committed. A crash midway leaves some tenants untold until the next change; their screens
    still refetch entitlements within 5 minutes, on focus and on reconnect (useEntitlements), so a
    missed event never leaves a stale banner. The correlation ID is derived from the decision, so
    a re-send is recognisable; the cache invalidation it triggers is idempotent. Codes only.
    """
    told = 0
    async for tenant in each_tenant(
        database, purpose=ANNOUNCE, when_read_only=ANNOUNCE_WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            await record_event(
                session,
                EntitlementChanged(source="licence", changed_fields=["status"]),
                aggregate_id=tenant,
                correlation_id=str(decided_event_id(decided_at, tenant)),
            )
        told += 1
    return told


async def run_once(database: Database, ports: Ports, *, now: datetime) -> Outcome | None:
    """One check in the strict order (condition 1): commit, then the seal, then the tenants."""
    async with database.platform_session() as session:
        outcome = await check(session, ports, now=now)
    if outcome is None:
        return None  # another runner, or not activated
    error = await ports.store.write_seal(outcome.seal)
    if error is not None:
        # The seal stays OLDER than the database: harmless, the next check writes it again.
        log.warning("licence_seal_not_written", error=error)
    if outcome.announce:
        await announce(database, now)
    return outcome


EVERY_SECONDS = 15 * 60  # §13.5; the coordinator kept 15 minutes for key_mismatch (12-11)


async def run_in_cluster(database: Database, settings: Settings, *, now: datetime) -> str:
    """One check with this pod's API client, Secrets and the licence core; a short outcome code.

    Every missing piece is a code, never a traceback, and never a state change: `not_in_cluster`,
    `secrets_not_named`, `core_missing` (the last decision stands until a check can run).
    """
    client = kube.in_cluster_client()
    namespace = kube.pod_namespace()
    if client is None or namespace is None:
        return "not_in_cluster"
    key_name = os.environ.get(KEY_SECRET_ENV, "")
    seal_name = os.environ.get(SEAL_SECRET_ENV, "")
    if not key_name or not seal_name:
        return "secrets_not_named"
    found = onprem.load_core()
    if found is None or not hasattr(found, "check_clock"):
        return "core_missing"  # a core without the S2b calls (v0.2.0's) can't check

    licence_file = settings.licence_file  # only the licensing module reads it (rule f)

    def file_document() -> bytes | None:
        if licence_file is None:
            return None
        try:
            return licence_file.read_bytes()
        except OSError:
            return None

    async with client:

        async def read_cluster() -> ClusterRead:
            return await read_cluster_uid(client)

        ports = Ports(
            store=SecretStore(client, namespace, key_name, seal_name),
            read_cluster=read_cluster,
            core=cast("Core", found),
            file_document=file_document,
        )
        outcome = await run_once(database, ports, now=now)
    if outcome is None:
        return "skipped"
    return outcome.decision.state.value
