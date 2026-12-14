"""Activation in the licence worker (WP-013 S2b-2; D-213, lane C's option A)."""

import os
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.modules.licensing.domain.activation import ActivationError
from app.modules.licensing.infra import installation
from app.modules.licensing.infra.cluster import ClusterRead
from app.modules.licensing.infra.installation import InstallationRecord
from app.modules.licensing.infra.keystore import KeyRead, ReadError
from app.modules.licensing.service import activation

UID = "6f0c1d2e-3a4b-4c5d-8e9f-0a1b2c3d4e5f"
INSTALLATION = "0b9c4f1e-7d2a-4c11-9e21-5a6b7c8d9e21"
NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)


class FakeCore:
    """The core's `cluster_fingerprint`, as a stand-in salted hash (the real one is the core's)."""

    def cluster_fingerprint(self, salt: str, cluster_uid: str | None) -> dict[str, str | None]:
        if cluster_uid is None:
            return {"cluster_uid": None}
        return {"cluster_uid": "h:" + (salt + cluster_uid).encode().hex()[:64].ljust(64, "0")}


class FakeStore:
    def __init__(self, key: bytes | None = None, write: ReadError | None = None) -> None:
        self.key, self.write, self.written = key, write, b""

    async def read_key(self) -> KeyRead:
        return KeyRead(self.key, None) if self.key else KeyRead(None, "missing")

    async def write_key_if_absent(self, key: bytes) -> ReadError | None:
        if self.write is None:
            self.written = key
        return self.write


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The installation record, in memory (the definers are DB-tested in tests/db)."""
    state: dict[str, Any] = {"record": None}

    async def read(_session: object) -> InstallationRecord | None:
        found: InstallationRecord | None = state["record"]
        return found

    async def record(_session: object, value: InstallationRecord) -> None:
        state["record"] = value

    monkeypatch.setattr(installation, "read", read)
    monkeypatch.setattr(installation, "record", record)
    return state


def _cluster(uid: str | None) -> activation.ReadCluster:
    async def read() -> ClusterRead:
        return ClusterRead(uid, None if uid else "timeout")

    return read


async def test_first_activation_writes_the_key_then_records_the_installation(
    db: dict[str, Any],
) -> None:
    store = FakeStore()
    found = await activation.initialise(
        None,  # type: ignore[arg-type]  # the fixture replaces every session use
        store=store,  # type: ignore[arg-type]  # the fake has the two methods used
        read_cluster=_cluster(UID),
        core=FakeCore(),
        new_installation_id=lambda: INSTALLATION,
    )
    assert found == INSTALLATION
    record = db["record"]
    public = Ed25519PrivateKey.from_private_bytes(store.written).public_key()
    assert record.public_key == public.public_bytes(Encoding.Raw, PublicFormat.Raw)
    assert (
        record.cluster_uid_hash == FakeCore().cluster_fingerprint(INSTALLATION, UID)["cluster_uid"]
    )


async def test_a_rebind_keeps_the_installation_id(db: dict[str, Any]) -> None:
    db["record"] = InstallationRecord(
        uuid.UUID(INSTALLATION), b"\x01" * 32, "lastseen.v1.1.x", None, None
    )
    store = FakeStore()
    found = await activation.initialise(
        None,  # type: ignore[arg-type]
        store=store,  # type: ignore[arg-type]
        read_cluster=_cluster(UID),
        core=FakeCore(),
        new_installation_id=lambda: "never-used",
    )
    assert found == INSTALLATION
    assert db["record"].public_key != b"\x01" * 32  # the new key's public half
    assert db["record"].last_seen == "lastseen.v1.1.x"  # the seal is kept


@pytest.mark.parametrize(
    ("uid", "write", "code"),
    [
        (None, None, "cluster_unverified"),
        (UID, "conflict", "key_conflict"),
    ],
)
async def test_init_refuses_with_a_code_and_records_nothing(
    db: dict[str, Any], uid: str | None, write: ReadError | None, code: str
) -> None:
    with pytest.raises(ActivationError, match=code) as caught:
        await activation.initialise(
            None,  # type: ignore[arg-type]
            store=FakeStore(write=write),  # type: ignore[arg-type]
            read_cluster=_cluster(uid),
            core=FakeCore(),
            new_installation_id=lambda: INSTALLATION,
        )
    assert db["record"] is None
    assert len(str(caught.value)) < 40  # a code, never key bytes


async def test_the_request_is_signed_with_the_recorded_key(db: dict[str, Any]) -> None:
    secret = os.urandom(32)  # a fresh key per run: none is ever committed
    public = (
        Ed25519PrivateKey.from_private_bytes(secret)
        .public_key()
        .public_bytes(Encoding.Raw, PublicFormat.Raw)
    )
    db["record"] = InstallationRecord(uuid.UUID(INSTALLATION), public, None, None, None)
    request = await activation.activation_request(
        None,  # type: ignore[arg-type]
        store=FakeStore(key=secret),  # type: ignore[arg-type]
        read_cluster=_cluster(UID),
        core=FakeCore(),
        now=NOW,
    )
    assert request["installation_id"] == INSTALLATION
    assert secret.hex() not in str(request)


@pytest.mark.parametrize(
    ("record", "key", "uid", "code"),
    [
        (False, True, UID, "not_initialised"),
        (True, True, None, "cluster_unverified"),
        (True, False, UID, "key_missing"),
        (True, True, UID, "key_mismatch"),  # the Secret holds another key than the record's
    ],
)
async def test_the_request_refuses_with_a_code(
    db: dict[str, Any], record: bool, key: bool, uid: str | None, code: str
) -> None:
    if record:
        db["record"] = InstallationRecord(uuid.UUID(INSTALLATION), b"\x05" * 32, None, None, None)
    with pytest.raises(ActivationError, match=code):
        await activation.activation_request(
            None,  # type: ignore[arg-type]
            store=FakeStore(key=os.urandom(32) if key else None),  # type: ignore[arg-type]
            read_cluster=_cluster(uid),
            core=FakeCore(),
            now=NOW,
        )


class ExistingKeyStore(FakeStore):
    """The Secret already holds a key (a re-run): writes refuse with `exists`."""

    def __init__(self, key: bytes) -> None:
        super().__init__(key=key, write="exists")


def _public(secret: bytes) -> bytes:
    return (
        Ed25519PrivateKey.from_private_bytes(secret)
        .public_key()
        .public_bytes(Encoding.Raw, PublicFormat.Raw)
    )


async def test_an_interrupted_first_activation_resumes_from_the_existing_key(
    db: dict[str, Any],
) -> None:
    secret = os.urandom(32)  # the key a crashed run wrote before its record
    found = await activation.initialise(
        None,  # type: ignore[arg-type]
        store=ExistingKeyStore(secret),  # type: ignore[arg-type]
        read_cluster=_cluster(UID),
        core=FakeCore(),
        new_installation_id=lambda: INSTALLATION,
    )
    assert found == INSTALLATION
    assert db["record"].public_key == _public(secret)  # recorded from the kept key, not a new one


async def test_a_finished_activation_is_left_as_it_is(db: dict[str, Any]) -> None:
    secret = os.urandom(32)
    db["record"] = InstallationRecord(uuid.UUID(INSTALLATION), _public(secret), "s", None, "h")
    before = db["record"]
    found = await activation.initialise(
        None,  # type: ignore[arg-type]
        store=ExistingKeyStore(secret),  # type: ignore[arg-type]
        read_cluster=_cluster(UID),
        core=FakeCore(),
        new_installation_id=lambda: "never-used",
    )
    assert (found, db["record"]) == (INSTALLATION, before)


async def test_another_installations_key_is_refused(db: dict[str, Any]) -> None:
    db["record"] = InstallationRecord(uuid.UUID(INSTALLATION), b"\x07" * 32, None, None, None)
    with pytest.raises(ActivationError, match="key_mismatch"):
        await activation.initialise(
            None,  # type: ignore[arg-type]
            store=ExistingKeyStore(os.urandom(32)),  # type: ignore[arg-type]
            read_cluster=_cluster(UID),
            core=FakeCore(),
            new_installation_id=lambda: INSTALLATION,
        )


# --- the CLI's commands (run_command) ---------------------------------------------------------


async def _run(command: str, store: FakeStore, uid: str | None = UID) -> dict[str, Any]:
    return await activation.run_command(
        command,
        session=None,  # type: ignore[arg-type]  # the installation record is faked (db fixture)
        store=store,  # type: ignore[arg-type]  # the keystore's surface, faked
        read_cluster=_cluster(uid),
        core=FakeCore(),
        now=NOW,
        new_installation_id=lambda: INSTALLATION,
    )


@pytest.mark.usefixtures("db")
async def test_init_then_request_from_the_cli() -> None:
    store = FakeStore()
    assert await _run("init", store) == {"installation_id": INSTALLATION}
    store.key = store.written
    request = await _run("request", store)
    assert request["installation_id"] == INSTALLATION
    assert request["format"] == "supportx-activation-request"


async def test_rebind_only_after_the_key_is_gone(db: dict[str, Any]) -> None:
    with pytest.raises(ActivationError, match=r"^not_initialised$"):
        await _run("rebind", FakeStore())  # nothing to re-bind before a first init
    store = FakeStore()
    await _run("init", store)
    store.key = store.written
    with pytest.raises(ActivationError, match=r"^rebind_key_present$"):
        await _run("rebind", store)  # never replaces a key that is there
    first = db["record"].public_key
    store.key, store.written = None, b""  # the operator deleted installation.key
    assert await _run("rebind", store) == {"installation_id": INSTALLATION, "rebound": True}
    assert db["record"].installation_id == uuid.UUID(INSTALLATION)
    assert db["record"].public_key != first  # a new key pair, the same installation


class FieldGone(FakeStore):
    """The chart keeps the key Secret; deployment.md's rebind deletes only its field."""

    async def read_key(self) -> KeyRead:
        return KeyRead(self.key, None) if self.key else KeyRead(None, "field_missing")


@pytest.mark.parametrize("store_type", [FakeStore, FieldGone], ids=["secret_gone", "field_gone"])
async def test_init_with_a_recorded_installation_and_no_key_needs_a_rebind(
    db: dict[str, Any], store_type: type[FakeStore]
) -> None:
    # Lane C's #913 review: `up` passes init on every run, so a restored database or a deleted
    # key must never get a new key quietly (a silent re-bind, then read-only). The k3d proof
    # found the real case is the Secret kept with its field deleted (field_missing).
    store = store_type()
    await _run("init", store)
    recorded = db["record"]
    store.key, store.written = None, b""  # the key is gone, the record is not
    with pytest.raises(ActivationError, match=r"^rebind_needed$"):
        await _run("init", store)
    assert store.written == b""  # no key written
    assert db["record"] is recorded  # the record untouched
    # The deliberate rebind works on the same state (deployment.md's procedure).
    assert await _run("rebind", store) == {"installation_id": INSTALLATION, "rebound": True}
    assert store.written != b""
    assert db["record"].public_key != recorded.public_key


class Corrupt(FakeStore):
    """The key field is there but holds no valid key (a hand edit, a damaged backup)."""

    async def read_key(self) -> KeyRead:
        return KeyRead(self.key, None) if self.key else KeyRead(None, "corrupt")


async def test_a_corrupt_key_is_never_gone_never_rebound_never_overwritten(
    db: dict[str, Any],
) -> None:
    # Lane C's #913 note: a field that is there but unusable is not a lost keystore. init and
    # rebind both stop on key_corrupt (support, never a rebind), and nothing is written.
    store = Corrupt()
    await _run("init", store)
    recorded = db["record"]
    store.key, store.written, store.write = None, b"", "exists"  # a corrupt value, still there
    with pytest.raises(ActivationError, match=r"^key_corrupt$"):
        await _run("init", store)  # not rebind_needed: offering a rebind would only fail later
    with pytest.raises(ActivationError, match=r"^key_corrupt$"):
        await _run("rebind", store)
    with pytest.raises(ActivationError, match=r"^key_corrupt$"):
        await _run("request", store)
    assert store.written == b""
    assert db["record"] is recorded


async def test_init_again_on_an_activated_installation_changes_nothing(
    db: dict[str, Any],
) -> None:
    store = FakeStore()
    await _run("init", store)
    recorded, store.key = db["record"], store.written
    store.written, store.write = b"", "exists"  # the real store refuses a second key
    assert await _run("init", store) == {"installation_id": INSTALLATION}
    assert store.written == b""
    assert db["record"] is recorded


@pytest.mark.usefixtures("db")
async def test_rebind_refuses_a_key_it_could_not_read() -> None:
    await _run("init", FakeStore())

    class Unreadable(FakeStore):
        async def read_key(self) -> KeyRead:
            return KeyRead(None, "forbidden")

    with pytest.raises(ActivationError, match=r"^key_forbidden$"):
        await _run("rebind", Unreadable())


@pytest.mark.usefixtures("db")
async def test_an_unknown_command_is_a_code() -> None:
    with pytest.raises(ActivationError, match=r"^unknown_command$"):
        await _run("import", FakeStore())
