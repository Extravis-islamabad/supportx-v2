"""Activation (WP-013 S2b-2; D-213, D-214): the request an install sends Extravis.

Runs in the licence worker (its ServiceAccount alone may read the key Secret): the installation
record, the key (through the API, by name), and the cluster's identity read now. The key is used
for one signature and held nowhere else: never logged, never in an exception or a return value.
"""

import os
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Protocol, cast

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.licensing.domain.activation import ActivationError, build_request
from app.modules.licensing.infra import installation, kube, onprem
from app.modules.licensing.infra.cluster import ClusterRead, read_cluster_uid
from app.modules.licensing.infra.keystore import KeyRead, SecretStore
from app.shared.ids import new_id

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


COMMANDS = ("init", "rebind", "request")  # `import` arrives with the licence store (S2b-3)


# The key is gone when its Secret is (`missing`) or when the Secret's key field is (`field_missing`:
# the chart keeps the Secret, resource-policy keep, and deployment.md's rebind deletes only its
# field). A field that is there but holds no valid key (`corrupt`) is NOT gone: no rebind is
# offered, as `write_key_if_absent` would refuse it anyway (`exists`), and it needs Extravis
# (lane C's #913 note). Unreadable (forbidden, timeout…) is never gone either.
KEY_GONE = frozenset({"missing", "field_missing"})


def _key_gone(read: KeyRead) -> bool:
    return read.key is None and read.error in KEY_GONE


async def run_command(  # noqa: PLR0913 - one command and what it runs against, explicit
    command: str,
    session: AsyncSession,
    *,
    store: SecretStore,
    read_cluster: ReadCluster,
    core: ClusterHasher,
    now: datetime,
    new_installation_id: Callable[[], str],
) -> dict[str, Any]:
    """One activation command (the CLI's), as a JSON-ready answer, or `ActivationError`.

    - `init`: the first activation; a re-run resumes safely (`initialise`). With an installation
      recorded and its key gone it is refused (`rebind_needed`): a new key would quietly re-bind
      the installation and make it read-only. `supportx-install up` passes init on every run
      (#913), so a restored database or a deleted key must stop for the operator's rebind.
    - `rebind`: after a lost keystore (deployment.md): only with an installation recorded and its
      key gone, so it is never a quiet second `init` and never replaces a key that is there.
    - `request`: the signed activation request to send Extravis (licence-draft's input).
    """
    if command == "init":
        if await installation.read(session) is not None and _key_gone(await store.read_key()):
            raise ActivationError("rebind_needed")  # noqa: EM101 - a stable code
        made = await initialise(
            session,
            store=store,
            read_cluster=read_cluster,
            core=core,
            new_installation_id=new_installation_id,
        )
        return {"installation_id": made}
    if command == "rebind":
        if await installation.read(session) is None:
            raise ActivationError("not_initialised")  # noqa: EM101 - a stable code
        read = await store.read_key()
        if read.error is None:
            # The key is there: nothing to re-bind, and a key that's there is never replaced.
            raise ActivationError("rebind_key_present")  # noqa: EM101 - a stable code
        if not _key_gone(read):
            code = f"key_{read.error}"  # unread is not gone: no re-bind
            raise ActivationError(code)
        made = await initialise(
            session,
            store=store,
            read_cluster=read_cluster,
            core=core,
            new_installation_id=new_installation_id,
        )
        return {"installation_id": made, "rebound": True}
    if command == "request":
        return await activation_request(
            session, store=store, read_cluster=read_cluster, core=core, now=now
        )
    raise ActivationError("unknown_command")  # noqa: EM101 - a stable code


# Names of environment variables holding the two Secrets' NAMES (no secret value): the chart sets
# both (S2b-4), to <release>-licence-key and <release>-licence-seal.
KEY_SECRET_ENV = "SUPPORTX_LICENCE_KEY_SECRET"  # noqa: S105 - a variable name, not a secret
SEAL_SECRET_ENV = "SUPPORTX_LICENCE_SEAL_SECRET"  # noqa: S105 - a variable name, not a secret


async def run_in_cluster(session: AsyncSession, command: str, *, now: datetime) -> dict[str, Any]:
    """`run_command` with this pod's API client, namespace, Secret names and the licence core.

    Every missing piece is a stable code, never a traceback: `not_in_cluster` (no service
    account), `secrets_not_named`, `core_missing` (the build carries no licence core).
    """
    client = kube.in_cluster_client()
    namespace = kube.pod_namespace()
    if client is None or namespace is None:
        raise ActivationError("not_in_cluster")  # noqa: EM101 - a stable code
    key_name, seal_name = os.environ.get(KEY_SECRET_ENV, ""), os.environ.get(SEAL_SECRET_ENV, "")
    if not key_name or not seal_name:
        raise ActivationError("secrets_not_named")  # noqa: EM101 - a stable code
    found = onprem.load_core()
    if found is None or not hasattr(found, "cluster_fingerprint"):
        raise ActivationError("core_missing")  # noqa: EM101 - a stable code
    core = cast("ClusterHasher", found)
    async with client:
        store = SecretStore(client, namespace, key_name, seal_name)

        async def read_cluster() -> ClusterRead:
            return await read_cluster_uid(client)

        return await run_command(
            command,
            session,
            store=store,
            read_cluster=read_cluster,
            core=core,
            now=now,
            new_installation_id=lambda: str(new_id()),  # UUIDv7, as every ID (§7.1)
        )
