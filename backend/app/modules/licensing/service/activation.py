"""Activation (WP-013 S2b-2; D-213, D-214): the request an install sends Extravis.

Runs in the licence worker (its ServiceAccount alone may read the key Secret): the installation
record, the key (through the API, by name), and the cluster's identity read now. The key is used
for one signature and held nowhere else: never logged, never in an exception or a return value.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.licensing.domain.activation import ActivationError, build_request
from app.modules.licensing.infra import installation
from app.modules.licensing.infra.cluster import ClusterRead
from app.modules.licensing.infra.keystore import SecretStore

ReadCluster = Callable[[], Awaitable[ClusterRead]]


class ClusterHasher(Protocol):
    """The licence core's `cluster_fingerprint` (core v0.2.0, D-213): the salted cluster hash."""

    def cluster_fingerprint(  # noqa: D102 - the core stub's contract
        self, salt: str, cluster_uid: str | None
    ) -> dict[str, str | None]: ...


async def activation_request(
    session: AsyncSession,
    *,
    store: SecretStore,
    read_cluster: ReadCluster,
    core: ClusterHasher,
    now: datetime,
) -> dict[str, Any]:
    """The signed activation request, or `ActivationError` with a stable code."""
    record = await installation.read(session)
    if record is None:
        raise ActivationError("not_initialised")  # noqa: EM101 - a stable code, not a message
    cluster = await read_cluster()
    if cluster.uid is None:
        raise ActivationError("cluster_unverified")  # noqa: EM101 - a stable code
    salted = core.cluster_fingerprint(str(record.installation_id), cluster.uid)["cluster_uid"]
    read = await store.read_key()
    if read.key is None:
        code = f"key_{read.error}"
        raise ActivationError(code)
    signer = Ed25519PrivateKey.from_private_bytes(read.key)
    public = signer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    if public != record.public_key:
        # The key Secret holds another installation's key (or a re-bind half done): refuse.
        raise ActivationError("key_mismatch")  # noqa: EM101 - a stable code
    return build_request(
        installation_id=str(record.installation_id),
        cluster_uid_hash=salted,
        public_key=public,
        sign=signer.sign,
        now=now,
    )


async def initialise(
    session: AsyncSession,
    *,
    store: SecretStore,
    read_cluster: ReadCluster,
    core: ClusterHasher,
    new_installation_id: Callable[[], str],
) -> str:
    """Make the installation key and record the installation; returns the installation ID.

    - First activation: a new installation ID and key pair.
    - **Re-bind** (the operator deleted `installation.key` after losing the keystore, a
      deliberate step in deployment.md): the same installation ID, a new key pair.
    - **A re-run resumes safely** (lane C): a key already in the Secret is read, never replaced.
      With no record yet (an install interrupted between the two writes) the record is written
      from it; with a matching record nothing changes; with another record it is `key_mismatch`.
    - Refused when the cluster can't be read now (`cluster_unverified`: activation binds the
      licence to it) or when another process wrote the Secret meanwhile (`key_conflict`).
    """
    cluster = await read_cluster()
    if cluster.uid is None:
        raise ActivationError("cluster_unverified")  # noqa: EM101 - a stable code
    record = await installation.read(session)
    installation_id = str(record.installation_id) if record else new_installation_id()
    signer = Ed25519PrivateKey.generate()
    secret = signer.private_bytes_raw()
    error = await store.write_key_if_absent(secret)
    del secret  # not kept after the write (Python can't wipe bytes; `signer` still holds it)
    if error == "exists":
        # A key is already there. Resume safely (lane C): read it, and either finish a first
        # activation that stopped before its record, or confirm a finished one. Never a second
        # key, never an overwrite; another installation's key is refused.
        read = await store.read_key()
        if read.key is None:
            code = f"key_{read.error}"
            raise ActivationError(code)
        signer = Ed25519PrivateKey.from_private_bytes(read.key)
        existing = signer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        if record is not None:
            if record.public_key != existing:
                raise ActivationError("key_mismatch")  # noqa: EM101 - a stable code
            return installation_id  # already activated: nothing to do
    elif error is not None:
        code = f"key_{error}"
        raise ActivationError(code)
    public = signer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    salted = core.cluster_fingerprint(installation_id, cluster.uid)["cluster_uid"]
    await installation.record(
        session,
        installation.InstallationRecord(
            installation_id=uuid.UUID(installation_id),
            public_key=public,
            last_seen=record.last_seen if record else None,
            mismatch_since=None,
            cluster_uid_hash=salted,
        ),
    )
    return installation_id
