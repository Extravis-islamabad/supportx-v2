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
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Protocol, cast

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.build_info import is_dev_build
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
from app.modules.licensing.domain.licence_order import LicenceStamp, Order, compare, rolled_back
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

    def build_profile(self) -> str: ...  # noqa: D102 - "release" or "dev" (the stub's contract)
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
    # The dev-test public key, for a dev core allowed in dev and test only (`dev_core_key`).
    dev_key: bytes | None = None


def dev_core_key(core: Core, settings: Settings) -> tuple[bytes | None, str | None]:
    """(the dev-test key to hand the core, or a refusal code): the API's rule (onprem.py).

    A release core gets no key. A dev core is used only in a dev build whose settings allow it
    (`licence_allow_dev_core`, which the settings refuse outside dev and test); otherwise the
    check refuses it, `core_dev_build`, as the API's verifier does. Rehearsal 12-11: the check
    and the import called `verify(raw)` without the key, so a dev core refused every licence, and
    a dev core was not refused where it isn't allowed.
    """
    if core.build_profile() == "release":
        return None, None
    if not (is_dev_build() and settings.licence_allow_dev_core):
        return None, "core_dev_build"
    return onprem.dev_public_key_bytes(settings.licence_dev_public_key), None


@dataclass(frozen=True)
class Outcome:
    """What the check decided, and what to do after the caller commits."""

    decision: Decision
    transitions: list[Transition]
    announce: bool  # state or reasons moved: every tenant's screens must update
    seal: Seal  # to write after the commit (condition 1)


CODE = re.compile(r"^[a-z_]{1,40}$")  # as 0242's licence_state_put_decision checks


def stored_codes(reasons: Sequence[str]) -> list[str]:
    """The reasons as the definer stores them: a code, or `licence_refused` for anything else.

    One odd message from the core (not a short code) would make the definer refuse, roll back
    every check, and leave the installation drifting to read-only with no reason stored (lane
    C's #893 review); it is kept as the generic refusal instead, never dropped. Duplicates go.
    """
    return list(dict.fromkeys(r if CODE.fullmatch(r) else "licence_refused" for r in reasons))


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
            licence = ports.core.verify(raw, dev_public_key=ports.dev_key)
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
    await licence_state.put_decision(session, decision.state.value, stored_codes(decision.reasons))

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


@asynccontextmanager
async def _in_cluster(settings: Settings) -> AsyncIterator[Ports | str]:
    """The pod's own ports (API client, Secrets, core, file), or a code for what is missing.

    Every missing piece is a code, never a traceback, and never a state change: `not_in_cluster`,
    `secrets_not_named`, `core_missing` (the last decision stands until a check can run).
    """
    client = kube.in_cluster_client()
    namespace = kube.pod_namespace()
    key_name = os.environ.get(KEY_SECRET_ENV, "")
    seal_name = os.environ.get(SEAL_SECRET_ENV, "")
    found = onprem.load_core()
    if client is None or namespace is None:
        yield "not_in_cluster"
        return
    if not key_name or not seal_name:
        await client.aclose()
        yield "secrets_not_named"
        return
    if found is None or not hasattr(found, "check_clock"):
        await client.aclose()
        yield "core_missing"  # a core without the S2b calls (v0.2.0's) can't check
        return
    dev_key, refused = dev_core_key(cast("Core", found), settings)
    if refused is not None:
        await client.aclose()
        yield refused
        return
    licence_file = settings.licence_file  # only the licensing module reads it (rule f)

    def file_document() -> bytes | None:
        if licence_file is None:
            return None
        try:
            return licence_file.read_bytes()
        except OSError:
            return None

    async def read_cluster() -> ClusterRead:
        return await read_cluster_uid(client)

    async with client:
        yield Ports(
            store=SecretStore(client, namespace, key_name, seal_name),
            read_cluster=read_cluster,
            core=cast("Core", found),
            file_document=file_document,
            dev_key=dev_key,
        )


async def run_in_cluster(database: Database, settings: Settings, *, now: datetime) -> str:
    """One check with this pod's ports; a short outcome code."""
    async with _in_cluster(settings) as ports:
        if isinstance(ports, str):
            return ports
        outcome = await run_once(database, ports, now=now)
    return "skipped" if outcome is None else outcome.decision.state.value


async def import_in_cluster(
    database: Database, settings: Settings, raw: bytes, *, now: datetime
) -> dict[str, str]:
    """`import_licence` with this pod's ports; a missing piece is a refusal code."""
    async with _in_cluster(settings) as ports:
        if isinstance(ports, str):
            raise ImportRefusedError(ports)
        return await import_licence(database, ports, raw, now=now)


OPEN_ENDED = "9999-12-31"  # the audit's `expires` for a licence without an end (a date, always)


class ImportRefusedError(ValueError):
    """The licence was not imported; `args[0]` is a stable code (labelled for the CLI's answer)."""


async def import_licence(
    database: Database, ports: Ports, raw: bytes, *, now: datetime
) -> dict[str, str]:
    """Import a licence (§13.2; D-212: also while read-only), then check once.

    Verified by the core; its order stamp, built from the verified payload only, must be newer
    than BOTH the seal's and the database's accepted stamps (anti-rollback, lane C): an older one,
    or a same-day one not marked as superseding the current, is refused. The same licence again
    is a no-op. Stored and audited (`licensing.licence_imported`) in one transaction; the check
    that follows commits its decision first, then writes the new stamp to the seal.
    """
    if len(raw) > licence_state.MAX_DOCUMENT_BYTES:
        raise ImportRefusedError("licence_too_large")  # noqa: EM101 - a stable code
    try:
        licence = ports.core.verify(raw, dev_public_key=ports.dev_key)
    except ports.core.LicenceError as refused:
        code = str(refused.args[0]) if refused.args else "licence_refused"
        raise ImportRefusedError(code) from None
    stamp = stamp_of(licence.payload, raw)
    seal = (await ports.store.read_seal()).seal
    async with database.platform_session() as session:
        record = await installation.read(session)
        if record is None:
            raise ImportRefusedError("not_initialised")  # noqa: EM101 - a stable code
        if record.last_seen is None:
            # The licence worker has not checked this installation once since its activation, so
            # no last-seen seal exists yet: a licence checked now would be `clock_missing`
            # (read-only). Never seeded here: a seal deleted later must still mean read-only
            # (lane C's rule). The worker checks within 30 s of activation; try again then.
            raise ImportRefusedError("activation_not_checked_yet")  # noqa: EM101 - a stable code
        stored = await licence_state.read(session)
        kept = [
            LicenceStamp.parse(text)
            for text in (seal.stamp if seal else None, stored.stamp if stored else None)
            if text
        ]
        for current in kept:
            order = compare(current, stamp)
            if order is Order.SAME:
                return {"outcome": "unchanged", "licence_id": stamp.licence_id}
            if order is not Order.NEWER:
                raise ImportRefusedError(order.value)  # licence_older | licence_same_date
        await licence_state.put_document(session, raw, stamp.text())
        data = json.loads(licence.payload)
        await append_licensing(
            session,
            "licensing.licence_imported",
            {
                "installation_id": str(record.installation_id),
                "licence_id": stamp.licence_id,
                "key_id": str(licence.key_id),
                "expires": str(data.get("expires_at") or OPEN_ENDED)[:10],
            },
        )
    outcome = await run_once(database, ports, now=now)
    state = outcome.decision.state.value if outcome is not None else "skipped"
    return {"outcome": "imported", "licence_id": stamp.licence_id, "state": state}
